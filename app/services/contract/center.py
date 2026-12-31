"""统一合同中心：主档、相对方、付款计划、项目分摊、变更、附件、待办与风险。

四层结构：contract（本模块 Contract）+ contract_party + contract_project + contract_payment_plan。
SALE 收入侧（客户 → 计收应收 → 收款核销）；PURCHASE 支出侧（供应商 → 付款应付 → 付款核销）。
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.pagination import PageParams
from app.core.scope import ScopeContext, assert_project_access, scope_condition
from app.models.contract import (
    ContractAttachment,
    ContractChange,
    ContractParty,
    ContractPaymentPlan,
    ContractProject,
    ContractTodo,
)
from app.models.enums import ContractStatus, CustomerStatus, PlanStatus
from app.models.finance import Payment
from app.models.iam import User
from app.models.platform import Customer
from app.models.project import Project
from app.models.vendor import Contract, Vendor, VendorProject
from app.services.common import company_code, ensure_files, users_by_role
from app.services.cost import payable as payable_service
from app.services.iam.audit import snapshot, write_audit
from app.services.iam.notification import notify_with_email
from app.utils.datetime import now, to_date, today
from app.utils.money import to_decimal
from app.utils.numbering import next_no
from app.workflow import engine

CATEGORIES = {"SALE", "PURCHASE", "FRAMEWORK", "LEASE", "LABOR", "OTHER"}
STATUSES = {item.value for item in ContractStatus}
PARTY_TYPES = {"CUSTOMER", "VENDOR", "OTHER"}
PARTY_ROLES = {"PARTY_A", "PARTY_B", "PARTY_C"}
DIRECTIONS = {"RECEIVE", "PAY"}
CATEGORY_CODES = {
    "SALE": "XS",
    "PURCHASE": "CG",
    "FRAMEWORK": "KJ",
    "LEASE": "ZL",
    "LABOR": "LW",
    "OTHER": "QT",
}
CHANGE_TYPES = {"AMOUNT", "SCHEDULE", "CLAUSE", "TERMINATE"}
CHANGE_FIELDS = {
    "amount",
    "currency",
    "name",
    "sign_date",
    "start_date",
    "end_date",
    "effective_date",
    "expiry_date",
    "pay_terms",
    "remark",
}
# 关键字段：执行中变更必须走合同变更流程
KEY_FIELDS = {
    "amount",
    "currency",
    "category",
    "customer_id",
    "vendor_id",
    "project_id",
    "main_project_id",
    "sign_date",
    "start_date",
    "end_date",
    "effective_date",
    "expiry_date",
}
DATE_FIELDS = {"sign_date", "start_date", "end_date", "effective_date", "expiry_date"}
# 有效/执行中状态（参与风险扫描与应付生成）
ACTIVE_STATUSES = {"SIGNED", "ACTIVE", "EXECUTING"}
TERMINAL_STATUSES = {"TERMINATED", "CANCELED", "ARCHIVED"}
AMOUNT_TOLERANCE = Decimal("0.01")


# ---------------------------------------------------------------- 查询与作用域
def _base_query(ctx: ScopeContext) -> Select:
    stmt = select(Contract)
    condition = scope_condition(ctx, Contract)
    if condition is not None:
        if not ctx.has_all:
            condition = or_(condition, Contract.owner_user_id == ctx.user_id)
        stmt = stmt.where(condition)
    return stmt


def _party_contract_ids(party_type: str, party_id: int) -> Select:
    return select(ContractParty.contract_id).where(
        ContractParty.party_type == party_type, ContractParty.party_id == party_id
    )


def _project_contract_ids(project_id: int) -> Select:
    return select(ContractProject.contract_id).where(ContractProject.project_id == project_id)


def list_contracts(
    db: Session,
    ctx: ScopeContext,
    params: PageParams,
    *,
    vendor_id: int | None = None,
    customer_id: int | None = None,
    project_id: int | None = None,
    category: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
    expiring_days: int | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    min_amount: Decimal | None = None,
    max_amount: Decimal | None = None,
) -> dict:
    stmt = _base_query(ctx)
    if vendor_id:
        stmt = stmt.where(
            or_(Contract.vendor_id == vendor_id, Contract.id.in_(_party_contract_ids("VENDOR", vendor_id)))
        )
    if customer_id:
        stmt = stmt.where(
            or_(
                Contract.customer_id == customer_id,
                Contract.id.in_(_party_contract_ids("CUSTOMER", customer_id)),
            )
        )
    if project_id:
        stmt = stmt.where(
            or_(
                Contract.project_id == project_id,
                Contract.main_project_id == project_id,
                Contract.id.in_(_project_contract_ids(project_id)),
            )
        )
    if category:
        stmt = stmt.where(Contract.category == category)
    if status:
        stmt = stmt.where(Contract.status == status)
    if keyword:
        stmt = stmt.where(
            or_(
                Contract.name.like(f"%{keyword}%"),
                Contract.no.like(f"%{keyword}%"),
                Contract.original_no.like(f"%{keyword}%"),
            )
        )
    if expiring_days is not None:
        deadline = today() + timedelta(days=max(expiring_days, 0))
        stmt = stmt.where(
            Contract.status.in_(list(ACTIVE_STATUSES)),
            func.coalesce(Contract.expiry_date, Contract.end_date).is_not(None),
            func.coalesce(Contract.expiry_date, Contract.end_date) <= deadline,
        )
    if date_from:
        stmt = stmt.where(func.coalesce(Contract.sign_date, Contract.effective_date) >= date_from)
    if date_to:
        stmt = stmt.where(func.coalesce(Contract.sign_date, Contract.effective_date) <= date_to)
    if min_amount is not None:
        stmt = stmt.where(Contract.amount >= min_amount)
    if max_amount is not None:
        stmt = stmt.where(Contract.amount <= max_amount)
    stmt = stmt.order_by(Contract.id.desc())
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one())
    items = list(db.execute(stmt.limit(params.page_size).offset(params.offset)).scalars().all())
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


def get_contract(db: Session, ctx: ScopeContext, contract_id: int) -> Contract:
    contract = db.execute(_base_query(ctx).where(Contract.id == contract_id)).scalar_one_or_none()
    if contract is None:
        raise NotFoundError("合同不存在或无权访问")
    return contract


# ---------------------------------------------------------------- 校验与规范化
def _validate_customer(db: Session, company_id: int, customer_id: int) -> Customer:
    customer = db.get(Customer, int(customer_id))
    if customer is None or customer.company_id != company_id:
        raise BusinessRuleError("客户不存在")
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户禁止新建合同")
    return customer


def _validate_vendor(db: Session, company_id: int, vendor_id: int) -> Vendor:
    vendor = db.get(Vendor, int(vendor_id))
    if vendor is None or vendor.company_id != company_id:
        raise BusinessRuleError("供应商不存在")
    if vendor.status == "BLACKLIST":
        raise BusinessRuleError("黑名单供应商不能签订合同")
    return vendor


def _validate_project(db: Session, ctx: ScopeContext, project_id: int | None) -> Project | None:
    if not project_id:
        return None
    project = db.get(Project, int(project_id))
    if project is None or project.company_id != ctx.company_id:
        raise BusinessRuleError("项目不存在")
    assert_project_access(db, ctx, project.id)
    if project.status in {"CLOSED", "ARCHIVED"}:
        raise BusinessRuleError("项目已关闭，不能新增合同")
    return project


def _validate_owner(db: Session, company_id: int, user_id: int | None) -> User:
    owner = db.get(User, int(user_id or 0))
    if owner is None or owner.company_id != company_id or owner.status != "ACTIVE":
        raise BusinessRuleError("合同负责人不存在或已停用")
    return owner


def _normalize_terms(raw: Any) -> list[dict]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BusinessRuleError("付款条款必须是数组")
    if len(raw) > 20:
        raise BusinessRuleError("付款条款不得超过 20 条")
    result = []
    for row in raw:
        if not isinstance(row, dict):
            raise BusinessRuleError("付款条款格式不正确")
        amount = to_decimal(row.get("amount"), field_name="条款金额")
        if amount < 0:
            raise BusinessRuleError("付款条款金额不能为负数")
        result.append(
            {
                "name": str(row.get("name") or "付款节点")[:64],
                "ratio": float(row.get("ratio") or 0),
                "amount": str(amount),
                "due_date": str(to_date(row.get("due_date")) or ""),
                "remark": str(row.get("remark") or "")[:255],
            }
        )
    return result


def _normalize_plans(raw: Any, category: str, total: Decimal) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BusinessRuleError("付款计划必须是数组")
    if len(raw) > 50:
        raise BusinessRuleError("付款计划不得超过 50 条")
    default_direction = "RECEIVE" if category == "SALE" else "PAY"
    result: list[dict[str, Any]] = []
    planned_total = Decimal("0.00")
    for index, row in enumerate(raw, start=1):
        if not isinstance(row, dict):
            raise BusinessRuleError("付款计划格式不正确")
        direction = str(row.get("direction") or default_direction).upper()
        if direction not in DIRECTIONS:
            raise BusinessRuleError("款项方向非法")
        ratio_raw = row.get("ratio")
        amount_raw = row.get("amount")
        amount = (
            to_decimal(amount_raw, field_name="计划金额")
            if amount_raw not in (None, "")
            else Decimal("0.00")
        )
        if amount == 0 and ratio_raw not in (None, "") and total > 0:
            amount = to_decimal(total * Decimal(str(ratio_raw)), field_name="计划金额")
        if amount < 0:
            raise BusinessRuleError("计划金额不能为负数")
        result.append(
            {
                "seq": int(row.get("seq") or index),
                "name": str(row.get("name") or f"第{index}期")[:128],
                "direction": direction,
                "ratio": Decimal(str(ratio_raw)) if ratio_raw not in (None, "") else None,
                "amount": amount,
                "plan_date": to_date(row.get("plan_date") or row.get("due_date")),
                "milestone_id": row.get("milestone_id"),
            }
        )
        planned_total += amount
    if result and abs(planned_total - total) > AMOUNT_TOLERANCE:
        raise BusinessRuleError("付款计划合计与合同金额不一致（容差 0.01）")
    return result


def _normalize_parties(
    db: Session,
    raw: Any,
    *,
    company_id: int,
    customer: Customer | None,
    vendor: Vendor | None,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    raw = raw or []
    if not isinstance(raw, list):
        raise BusinessRuleError("相对方必须是数组")
    if len(raw) > 20:
        raise BusinessRuleError("相对方不得超过 20 个")
    has_main = False
    for index, row in enumerate(raw):
        if not isinstance(row, dict):
            raise BusinessRuleError("相对方格式不正确")
        party_type = str(row.get("party_type") or "OTHER").upper()
        if party_type not in PARTY_TYPES:
            raise BusinessRuleError("相对方类型非法")
        role = str(row.get("role") or "PARTY_B").upper()
        if role not in PARTY_ROLES:
            raise BusinessRuleError("相对方角色非法")
        party_id = row.get("party_id")
        name = str(row.get("name") or "")[:255] or None
        if party_id:
            party_id = int(party_id)
            if party_type == "CUSTOMER":
                target = customer if customer is not None and customer.id == party_id else db.get(Customer, party_id)
                if target is None or target.company_id != company_id:
                    raise BusinessRuleError("客户不存在")
                name = name or target.name
            elif party_type == "VENDOR":
                target_vendor = vendor if vendor is not None and vendor.id == party_id else db.get(Vendor, party_id)
                if target_vendor is None or target_vendor.company_id != company_id:
                    raise BusinessRuleError("供应商不存在")
                name = name or target_vendor.name
        is_main = bool(row.get("is_main", index == 0)) and not has_main
        if is_main:
            has_main = True
        result.append(
            {
                "party_type": party_type,
                "party_id": int(party_id) if party_id else None,
                "role": role,
                "is_main": is_main,
                "name": name,
                "contact_snapshot_json": row.get("contact_snapshot_json") or row.get("contact_snapshot") or {},
            }
        )
    if not result:
        if customer is not None:
            result.append(
                {
                    "party_type": "CUSTOMER",
                    "party_id": customer.id,
                    "role": "PARTY_A",
                    "is_main": True,
                    "name": customer.name,
                    "contact_snapshot_json": {},
                }
            )
        if vendor is not None:
            result.append(
                {
                    "party_type": "VENDOR",
                    "party_id": vendor.id,
                    "role": "PARTY_B" if customer is not None else "PARTY_A",
                    "is_main": customer is None,
                    "name": vendor.name,
                    "contact_snapshot_json": {},
                }
            )
    return result


def _normalize_project_links(
    db: Session, ctx: ScopeContext, raw: Any, total: Decimal
) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise BusinessRuleError("关联项目必须是数组")
    result: list[dict[str, Any]] = []
    allocated_total = Decimal("0.00")
    seen: set[int] = set()
    for row in raw:
        if not isinstance(row, dict):
            raise BusinessRuleError("关联项目格式不正确")
        project = _validate_project(db, ctx, int(row.get("project_id") or 0))
        if project is None:
            raise BusinessRuleError("请选择关联项目")
        if project.id in seen:
            raise BusinessRuleError("关联项目重复")
        seen.add(project.id)
        amount = to_decimal(row.get("amount_allocated"), field_name="分摊金额")
        if amount < 0:
            raise BusinessRuleError("分摊金额不能为负数")
        allocated_total += amount
        result.append(
            {
                "project_id": project.id,
                "is_main": bool(row.get("is_main")),
                "amount_allocated": amount,
                "remark": str(row.get("remark") or "")[:255] or None,
            }
        )
    if result and allocated_total > total + AMOUNT_TOLERANCE:
        raise BusinessRuleError("项目分摊金额合计不得超过合同金额")
    return result


def _upsert_vendor_project(db: Session, contract: Contract, vendor: Vendor) -> None:
    if not contract.project_id or contract.vendor_id is None:
        return
    row = db.execute(
        select(VendorProject).where(
            VendorProject.vendor_id == vendor.id,
            VendorProject.project_id == contract.project_id,
            VendorProject.contract_id == contract.id,
        )
    ).scalar_one_or_none()
    if row is None:
        row = VendorProject(
            company_id=vendor.company_id,
            vendor_id=vendor.id,
            project_id=contract.project_id,
            contract_id=contract.id,
            role="分包商",
            contract_amount=contract.amount,
            paid_amount=Decimal("0"),
            settled_amount=Decimal("0"),
            score=vendor.score,
        )
        db.add(row)
    else:
        row.contract_amount = contract.amount
    db.flush()


def _sync_vendor_project_amount(db: Session, contract: Contract) -> None:
    if contract.vendor_id is None:
        return
    rows = list(
        db.execute(
            select(VendorProject).where(
                VendorProject.vendor_id == contract.vendor_id,
                VendorProject.contract_id == contract.id,
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.contract_amount = contract.amount


def _counterparty_name(db: Session, contract: Contract) -> str:
    if contract.customer_id:
        customer = db.get(Customer, contract.customer_id)
        if customer is not None:
            return customer.name
    if contract.vendor_id:
        vendor = db.get(Vendor, contract.vendor_id)
        if vendor is not None:
            return vendor.name
    party = db.execute(
        select(ContractParty).where(ContractParty.contract_id == contract.id).order_by(ContractParty.id)
    ).scalars().first()
    if party is not None:
        return party.name or ""
    return ""


def _ensure_counterparties(db: Session, contract: Contract) -> None:
    """签署/激活前校验相对方有效性（黑名单禁止签署）。"""
    if contract.category == "SALE":
        if not contract.customer_id:
            raise BusinessRuleError("销售合同必须关联有效客户")
        customer = db.get(Customer, contract.customer_id)
        if customer is None or customer.company_id != contract.company_id:
            raise BusinessRuleError("销售合同必须关联有效客户")
        if customer.status == CustomerStatus.BLACKLIST.value:
            raise BusinessRuleError("黑名单客户禁止签署合同")
    elif contract.category == "PURCHASE":
        if not contract.vendor_id:
            raise BusinessRuleError("采购合同必须关联合格供应商")
        vendor = db.get(Vendor, contract.vendor_id)
        if vendor is None or vendor.company_id != contract.company_id:
            raise BusinessRuleError("采购合同必须关联合格供应商")
        if vendor.status == "BLACKLIST":
            raise BusinessRuleError("黑名单供应商不能签订合同")
    elif contract.category == "FRAMEWORK" and not contract.customer_id and not contract.vendor_id:
        raise BusinessRuleError("框架协议必须至少关联一个相对方")


def _extract_flags(payload: dict[str, Any]) -> list[str]:
    raw = payload.get("flags") or []
    flags: set[str] = set()
    if isinstance(raw, list):
        flags.update(str(item).strip().upper() for item in raw if str(item).strip())
    if payload.get("unlimited_liability"):
        flags.add("UNLIMITED_LIABILITY")
    if payload.get("exclusive_clause"):
        flags.add("EXCLUSIVE")
    return sorted(flags)


def _optional_decimal(value: Any, field_name: str) -> Decimal | None:
    if value in (None, ""):
        return None
    result = to_decimal(value, field_name=field_name)
    return result


def _contract_no(db: Session, company_id: int, category: str) -> str:
    code = CATEGORY_CODES.get(category, "QT")
    prefix = f"HT-{today().year}-{company_code(db, company_id)}-{code}"
    return next_no(db, prefix)


# ---------------------------------------------------------------- 创建与更新
def create_contract(db: Session, user: User, ctx: ScopeContext, payload: dict[str, Any]) -> Contract:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise BusinessRuleError("合同名称不能为空")
    category = str(payload.get("category") or "PURCHASE").upper()
    if category not in CATEGORIES:
        raise BusinessRuleError("合同类别非法")
    amount = to_decimal(payload.get("amount"), field_name="合同金额")
    if amount < 0:
        raise BusinessRuleError("合同金额不能为负数")
    currency = str(payload.get("currency") or "CNY")[:8] or "CNY"
    sign_date = to_date(payload.get("sign_date"))
    effective_date = to_date(payload.get("effective_date")) or to_date(payload.get("start_date"))
    expiry_date = to_date(payload.get("expiry_date")) or to_date(payload.get("end_date"))
    start_date = to_date(payload.get("start_date")) or effective_date
    end_date = to_date(payload.get("end_date")) or expiry_date
    if effective_date and expiry_date and expiry_date < effective_date:
        raise BusinessRuleError("合同到期日不能早于生效日")
    if start_date and end_date and end_date < start_date:
        raise BusinessRuleError("合同结束日期不能早于开始日期")

    raw_parties = payload.get("parties") or []
    customer_id = payload.get("customer_id")
    vendor_id = payload.get("vendor_id")
    if isinstance(raw_parties, list):
        for row in raw_parties:
            if not isinstance(row, dict):
                continue
            party_type = str(row.get("party_type") or "").upper()
            if party_type == "CUSTOMER" and not customer_id and row.get("party_id"):
                customer_id = int(row["party_id"])
            if party_type == "VENDOR" and not vendor_id and row.get("party_id"):
                vendor_id = int(row["party_id"])
    customer = _validate_customer(db, user.company_id, customer_id) if customer_id else None
    vendor = _validate_vendor(db, user.company_id, vendor_id) if vendor_id else None
    if category == "SALE" and customer is None:
        raise BusinessRuleError("销售合同必须关联有效客户")
    if category == "PURCHASE" and vendor is None:
        raise BusinessRuleError("采购合同必须关联合格供应商")
    if category == "FRAMEWORK" and customer is None and vendor is None:
        raise BusinessRuleError("框架协议必须至少关联一个相对方")

    parties = _normalize_parties(
        db, raw_parties, company_id=user.company_id, customer=customer, vendor=vendor
    )
    for party in parties:
        if party["party_type"] == "CUSTOMER" and customer is None and party["party_id"]:
            customer = _validate_customer(db, user.company_id, party["party_id"])
        if party["party_type"] == "VENDOR" and vendor is None and party["party_id"]:
            vendor = _validate_vendor(db, user.company_id, party["party_id"])

    plan_rows = _normalize_plans(payload.get("payment_plans") or [], category, amount)
    link_rows = _normalize_project_links(db, ctx, payload.get("projects") or [], amount)

    main_project_id = payload.get("main_project_id")
    project_id = payload.get("project_id")
    if link_rows:
        main_link = next((row for row in link_rows if row["is_main"]), None)
        if main_link is not None and not main_project_id:
            main_project_id = main_link["project_id"]
        if not project_id and main_project_id:
            project_id = main_project_id
    project = _validate_project(db, ctx, project_id)
    main_project = _validate_project(db, ctx, main_project_id)
    project_ref = project or main_project
    if project_ref is not None and not project_id:
        project_id = project_ref.id

    owner = _validate_owner(db, user.company_id, payload.get("owner_user_id") or user.id)
    file_id = payload.get("file_id")
    files = ensure_files(db, [file_id] if file_id else [], user.company_id)

    submit_flag = bool(payload.get("submit"))
    activate_flag = bool(payload.get("activate"))
    status = ContractStatus.DRAFT.value
    if submit_flag:
        status = ContractStatus.APPROVING.value
    elif activate_flag:
        status = "ACTIVE"

    contract = Contract(
        company_id=user.company_id,
        dept_id=payload.get("dept_id") or owner.dept_id or user.dept_id,
        project_id=project_id,
        main_project_id=main_project_id,
        creator_id=user.id,
        no=_contract_no(db, user.company_id, category),
        original_no=str(payload.get("original_no") or "").strip()[:64] or None,
        category=category,
        vendor_id=vendor.id if vendor else None,
        customer_id=customer.id if customer else None,
        name=name[:255],
        amount=amount,
        amount_excl_tax=_optional_decimal(payload.get("amount_excl_tax"), "不含税金额"),
        tax_rate=_optional_decimal(payload.get("tax_rate"), "税率"),
        currency=currency,
        sign_date=sign_date,
        start_date=start_date,
        end_date=end_date,
        effective_date=effective_date,
        expiry_date=expiry_date,
        pay_terms_json=_normalize_terms(payload.get("pay_terms") or payload.get("pay_terms_json")),
        file_id=files[0] if files else None,
        owner_user_id=owner.id,
        status=status,
        remark=(payload.get("remark") or "")[:1000],
    )
    db.add(contract)
    db.flush()

    for party in parties:
        db.add(ContractParty(company_id=user.company_id, contract_id=contract.id, **party))
    for row in link_rows:
        db.add(ContractProject(company_id=user.company_id, contract_id=contract.id, **row))
    for row in plan_rows:
        db.add(
            ContractPaymentPlan(
                company_id=user.company_id,
                contract_id=contract.id,
                seq=row["seq"],
                name=row["name"],
                direction=row["direction"],
                ratio=row["ratio"],
                amount=row["amount"],
                plan_date=row["plan_date"],
                milestone_id=row["milestone_id"],
                status=PlanStatus.UNPAID.value,
            )
        )
    db.flush()
    if vendor is not None and contract.project_id:
        _upsert_vendor_project(db, contract, vendor)
    write_audit(
        db, user=user, action="CREATE_CONTRACT", target_type="CONTRACT", target_id=contract.id, after=snapshot(contract)
    )
    if submit_flag:
        _start_contract_workflow(db, user, contract, flags=_extract_flags(payload))
    elif activate_flag:
        _on_contract_active(db, contract)
    return contract


def create_draft_from_project(
    db: Session, user: User, ctx: ScopeContext, project_id: int, payload: dict[str, Any] | None = None
) -> Contract:
    """立项通过后一键创建客户销售合同草稿。"""
    payload = payload or {}
    project = _validate_project(db, ctx, project_id)
    if project is None:
        raise NotFoundError("项目不存在")
    if not project.customer_id:
        raise BusinessRuleError("项目未关联客户，无法创建销售合同草稿")
    data = {
        "category": "SALE",
        "name": payload.get("name") or f"{project.name}销售合同",
        "customer_id": project.customer_id,
        "project_id": project.id,
        "main_project_id": project.id,
        "amount": payload.get("amount") or project.contract_amount or 0,
        "currency": payload.get("currency") or "CNY",
        "owner_user_id": payload.get("owner_user_id") or project.manager_id or user.id,
        "sign_date": payload.get("sign_date"),
        "effective_date": payload.get("effective_date") or payload.get("start_date"),
        "expiry_date": payload.get("expiry_date") or payload.get("end_date"),
        "remark": payload.get("remark") or f"由项目 {project.no} 立项生成",
    }
    return create_contract(db, user, ctx, data)


def _differs(contract: Contract, payload: dict[str, Any], field: str) -> bool:
    if field not in payload:
        return False
    candidate = payload.get(field)
    if field == "amount":
        return to_decimal(candidate, field_name="合同金额") != Decimal(str(contract.amount or 0))
    if field in DATE_FIELDS:
        return to_date(candidate) != getattr(contract, field)
    if field in {"customer_id", "vendor_id", "project_id", "main_project_id"}:
        current = getattr(contract, field)
        return (int(candidate) if candidate else None) != (int(current) if current else None)
    return str(candidate or "") != str(getattr(contract, field) or "")


def update_contract(
    db: Session, user: User, ctx: ScopeContext, contract_id: int, payload: dict[str, Any]
) -> Contract:
    contract = get_contract(db, ctx, contract_id)
    if contract.status == ContractStatus.TERMINATED.value:
        raise BusinessRuleError("已终止合同不能修改")
    if contract.status == ContractStatus.CANCELED.value:
        raise BusinessRuleError("已作废合同不能修改")
    if contract.status == ContractStatus.ARCHIVED.value:
        raise BusinessRuleError("已归档合同不能修改")
    expected = payload.get("version")
    if expected is not None and int(expected) != int(contract.version or 1):
        raise ConflictError("合同已被修改，请刷新后重试")
    editable = contract.status == ContractStatus.DRAFT.value
    if not editable:
        changed_keys = [field for field in KEY_FIELDS if _differs(contract, payload, field)]
        if "pay_terms" in payload and _normalize_terms(payload.get("pay_terms")) != (
            contract.pay_terms_json or []
        ):
            changed_keys.append("pay_terms")
        for collection_field, label in (
            ("parties", "相对方"),
            ("projects", "关联项目"),
            ("payment_plans", "付款计划"),
        ):
            if payload.get(collection_field):
                changed_keys.append(label)
        if changed_keys:
            raise BusinessRuleError(
                "执行中合同的关键字段变更请通过合同变更流程处理：" + "、".join(changed_keys)
            )
    before = snapshot(contract)
    if payload.get("name") is not None and str(payload["name"]).strip():
        contract.name = str(payload["name"]).strip()[:255]
    if "original_no" in payload:
        contract.original_no = str(payload.get("original_no") or "").strip()[:64] or None
    if payload.get("amount") is not None:
        amount = to_decimal(payload["amount"], field_name="合同金额")
        if amount < 0:
            raise BusinessRuleError("合同金额不能为负数")
        contract.amount = amount
    if payload.get("currency") is not None:
        contract.currency = str(payload["currency"])[:8] or "CNY"
    if payload.get("category") is not None:
        category = str(payload["category"]).upper()
        if category not in CATEGORIES:
            raise BusinessRuleError("合同类别非法")
        contract.category = category
    if payload.get("sign_date") is not None:
        contract.sign_date = to_date(payload["sign_date"])
    if payload.get("start_date") is not None:
        contract.start_date = to_date(payload["start_date"])
    if payload.get("end_date") is not None:
        contract.end_date = to_date(payload["end_date"])
    if payload.get("effective_date") is not None:
        contract.effective_date = to_date(payload["effective_date"])
    if payload.get("expiry_date") is not None:
        contract.expiry_date = to_date(payload["expiry_date"])
    if payload.get("project_id") is not None:
        project = _validate_project(db, ctx, payload["project_id"] or None)
        contract.project_id = project.id if project else None
    if payload.get("main_project_id") is not None:
        main_project = _validate_project(db, ctx, payload["main_project_id"] or None)
        contract.main_project_id = main_project.id if main_project else None
    if payload.get("amount_excl_tax") is not None:
        contract.amount_excl_tax = _optional_decimal(payload["amount_excl_tax"], "不含税金额")
    if payload.get("tax_rate") is not None:
        contract.tax_rate = _optional_decimal(payload["tax_rate"], "税率")
    if payload.get("pay_terms") is not None or payload.get("pay_terms_json") is not None:
        contract.pay_terms_json = _normalize_terms(payload.get("pay_terms") or payload.get("pay_terms_json"))
    if payload.get("file_id") is not None:
        ids = ensure_files(db, [payload["file_id"]] if payload["file_id"] else [], user.company_id)
        contract.file_id = ids[0] if ids else None
    if payload.get("owner_user_id") is not None:
        contract.owner_user_id = _validate_owner(db, user.company_id, payload["owner_user_id"]).id
    if payload.get("remark") is not None:
        contract.remark = str(payload["remark"])[:1000]
    effective = contract.effective_date or contract.start_date
    expiry = contract.expiry_date or contract.end_date
    if effective and expiry and expiry < effective:
        raise BusinessRuleError("合同到期日不能早于生效日")
    if contract.start_date and contract.end_date and contract.end_date < contract.start_date:
        raise BusinessRuleError("合同结束日期不能早于开始日期")
    if contract.category == "SALE" and not contract.customer_id:
        raise BusinessRuleError("销售合同必须关联有效客户")
    if contract.category == "PURCHASE" and not contract.vendor_id:
        raise BusinessRuleError("采购合同必须关联合格供应商")
    if editable:
        if payload.get("parties"):
            customer = db.get(Customer, contract.customer_id) if contract.customer_id else None
            vendor = db.get(Vendor, contract.vendor_id) if contract.vendor_id else None
            parties = _normalize_parties(
                db, payload["parties"], company_id=user.company_id, customer=customer, vendor=vendor
            )
            db.execute(delete(ContractParty).where(ContractParty.contract_id == contract.id))
            for party in parties:
                db.add(ContractParty(company_id=user.company_id, contract_id=contract.id, **party))
        if payload.get("projects"):
            links = _normalize_project_links(db, ctx, payload["projects"], Decimal(str(contract.amount or 0)))
            db.execute(delete(ContractProject).where(ContractProject.contract_id == contract.id))
            for row in links:
                db.add(ContractProject(company_id=user.company_id, contract_id=contract.id, **row))
        if payload.get("payment_plans"):
            plans = _normalize_plans(payload["payment_plans"], contract.category, Decimal(str(contract.amount or 0)))
            db.execute(delete(ContractPaymentPlan).where(ContractPaymentPlan.contract_id == contract.id))
            for row in plans:
                db.add(
                    ContractPaymentPlan(
                        company_id=user.company_id,
                        contract_id=contract.id,
                        seq=row["seq"],
                        name=row["name"],
                        direction=row["direction"],
                        ratio=row["ratio"],
                        amount=row["amount"],
                        plan_date=row["plan_date"],
                        milestone_id=row["milestone_id"],
                        status=PlanStatus.UNPAID.value,
                    )
                )
    contract.version = int(contract.version or 1) + 1
    db.flush()
    if contract.vendor_id is not None and contract.project_id:
        vendor = db.get(Vendor, contract.vendor_id)
        if vendor is not None:
            _upsert_vendor_project(db, contract, vendor)
    write_audit(
        db,
        user=user,
        action="UPDATE_CONTRACT",
        target_type="CONTRACT",
        target_id=contract.id,
        before=before,
        after=snapshot(contract),
    )
    return contract


# ---------------------------------------------------------------- 审批与状态流转
def _start_contract_workflow(
    db: Session,
    user: User,
    contract: Contract,
    *,
    flags: list[str] | None = None,
    change: ContractChange | None = None,
) -> Any:
    context: dict[str, Any] = {
        "contract_id": contract.id,
        "contract_no": contract.no,
        "category": contract.category,
        "amount": str(contract.amount),
        "counterparty": _counterparty_name(db, contract),
        "flags": flags or [],
    }
    title = f"合同审批：{contract.name}"
    if change is not None:
        context["change_id"] = change.id
        context["change_type"] = change.type
        title = f"合同变更审批：{contract.no}"
    try:
        instance = engine.start_workflow(
            db,
            company_id=contract.company_id,
            dept_id=contract.dept_id or user.dept_id,
            project_id=contract.main_project_id or contract.project_id,
            initiator=user,
            def_code="CONTRACT",
            biz_type="CONTRACT",
            biz_id=contract.id,
            title=title,
            context=context,
        )
    except BusinessRuleError:
        raise
    contract.instance_id = instance.id
    db.flush()
    return instance


def submit_contract(
    db: Session, user: User, ctx: ScopeContext, contract_id: int, payload: dict[str, Any] | None = None
) -> Contract:
    payload = payload or {}
    contract = get_contract(db, ctx, contract_id)
    if contract.status not in {ContractStatus.DRAFT.value}:
        raise BusinessRuleError("仅草稿状态合同可提交审批")
    if Decimal(str(contract.amount or 0)) < 0:
        raise BusinessRuleError("合同金额不能为负数")
    _ensure_counterparties(db, contract)
    plan_total = db.execute(
        select(func.coalesce(func.sum(ContractPaymentPlan.amount), 0)).where(
            ContractPaymentPlan.contract_id == contract.id
        )
    ).scalar_one()
    plan_count = int(
        db.execute(
            select(func.count(ContractPaymentPlan.id)).where(ContractPaymentPlan.contract_id == contract.id)
        ).scalar_one()
    )
    if plan_count and abs(Decimal(str(plan_total or 0)) - Decimal(str(contract.amount or 0))) > AMOUNT_TOLERANCE:
        raise BusinessRuleError("付款计划合计与合同金额不一致（容差 0.01）")
    before = snapshot(contract)
    contract.status = ContractStatus.APPROVING.value
    contract.version = int(contract.version or 1) + 1
    db.flush()
    _start_contract_workflow(db, user, contract, flags=_extract_flags(payload))
    write_audit(
        db,
        user=user,
        action="SUBMIT_CONTRACT",
        target_type="CONTRACT",
        target_id=contract.id,
        before=before,
        after=snapshot(contract),
    )
    return contract


def _on_contract_active(db: Session, contract: Contract) -> None:
    """合同签署/激活后：PURCHASE 生成应付（按付款计划或整额），幂等。"""
    if contract.category == "PURCHASE":
        payable_service.create_from_contract(db, contract)


def on_contract_approved(db: Session, instance: Any) -> None:
    context = instance.context_json or {}
    if context.get("change_id"):
        on_contract_change_approved(db, instance)
        return
    contract = db.get(Contract, instance.biz_id)
    if contract is None:
        raise BusinessRuleError("合同不存在")
    before = {"status": contract.status}
    contract.status = "SIGNED"
    contract.version = int(contract.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=None,
        action="CONTRACT_APPROVED",
        target_type="CONTRACT",
        target_id=contract.id,
        company_id=contract.company_id,
        before=before,
        after={"status": contract.status, "instance_id": instance.id},
    )
    notify_with_email(
        db,
        company_id=contract.company_id,
        user_ids=[uid for uid in (contract.owner_user_id, instance.initiator_id) if uid],
        title=f"合同审批通过：{contract.name}",
        content=f"合同 {contract.no} 已审批通过，请办理用印与签署。",
        type="APPROVAL",
        biz_type="CONTRACT",
        biz_id=contract.id,
        link=f"/contracts/{contract.id}",
        email=False,
    )


def on_contract_rejected(db: Session, instance: Any) -> None:
    context = instance.context_json or {}
    if context.get("change_id"):
        on_contract_change_rejected(db, instance)
        return
    contract = db.get(Contract, instance.biz_id)
    if contract is None:
        return
    before = {"status": contract.status}
    contract.status = ContractStatus.DRAFT.value
    contract.version = int(contract.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=None,
        action="CONTRACT_REJECTED",
        target_type="CONTRACT",
        target_id=contract.id,
        company_id=contract.company_id,
        before=before,
        after={"status": contract.status},
    )
    notify_with_email(
        db,
        company_id=contract.company_id,
        user_ids=[uid for uid in (instance.initiator_id,) if uid],
        title=f"合同审批被驳回：{contract.name}",
        content=f"合同 {contract.no} 审批被驳回，已退回草稿。",
        type="APPROVAL",
        biz_type="CONTRACT",
        biz_id=contract.id,
        link=f"/contracts/{contract.id}",
        email=False,
    )


def seal_contract(
    db: Session, user: User, ctx: ScopeContext, contract_id: int, payload: dict[str, Any]
) -> Contract:
    """用印登记：审批通过（SIGNED）后办理用印，状态推进为执行中并生成应付。"""
    contract = get_contract(db, ctx, contract_id)
    if contract.status == ContractStatus.CANCELED.value:
        raise BusinessRuleError("已作废合同不能办理用印")
    if contract.status in TERMINAL_STATUSES:
        raise BusinessRuleError("已终止或归档的合同不能办理用印")
    _ensure_counterparties(db, contract)
    seal_status = str(payload.get("seal_status") or "SEALED").upper()[:16]
    before = {"seal_status": contract.seal_status, "status": contract.status, "seal_by": contract.seal_by}
    contract.seal_status = seal_status
    contract.seal_by = user.id
    contract.sealed_at = now()
    if contract.status == "SIGNED" or (
        contract.status == ContractStatus.DRAFT.value and payload.get("activate")
    ):
        contract.status = "EXECUTING"
    if payload.get("remark"):
        contract.remark = ((contract.remark or "") + f"｜用印：{str(payload['remark'])[:180]}")[:1000]
    contract.version = int(contract.version or 1) + 1
    db.flush()
    if contract.status in ACTIVE_STATUSES:
        _on_contract_active(db, contract)
    write_audit(
        db,
        user=user,
        action="CONTRACT_SEAL",
        target_type="CONTRACT",
        target_id=contract.id,
        before=before,
        after={"seal_status": contract.seal_status, "status": contract.status, "seal_by": user.id},
    )
    return contract


def activate_contract(db: Session, user: User, ctx: ScopeContext, contract_id: int) -> Contract:
    contract = get_contract(db, ctx, contract_id)
    if contract.status == ContractStatus.CANCELED.value:
        raise BusinessRuleError("已作废合同不能激活")
    if contract.status in TERMINAL_STATUSES:
        raise BusinessRuleError("已终止或归档的合同不能激活")
    if contract.status in {"ACTIVE", "EXECUTING"}:
        return contract
    _ensure_counterparties(db, contract)
    before = {"status": contract.status}
    contract.status = "EXECUTING"
    contract.version = int(contract.version or 1) + 1
    db.flush()
    _on_contract_active(db, contract)
    write_audit(
        db,
        user=user,
        action="CONTRACT_ACTIVATE",
        target_type="CONTRACT",
        target_id=contract.id,
        before=before,
        after={"status": contract.status},
    )
    return contract


def change_status(
    db: Session, user: User, ctx: ScopeContext, contract_id: int, status: str, reason: str | None = None
) -> Contract:
    if status not in STATUSES:
        raise BusinessRuleError("合同状态非法")
    contract = get_contract(db, ctx, contract_id)
    if contract.status == status:
        return contract
    if contract.status == ContractStatus.TERMINATED.value:
        raise BusinessRuleError("已终止合同不能变更状态")
    if contract.status == ContractStatus.CANCELED.value:
        raise BusinessRuleError("已作废合同不能变更状态")
    if status == ContractStatus.TERMINATED.value and not (reason and len(reason.strip()) >= 3):
        raise BusinessRuleError("终止合同必须填写原因")
    if status == ContractStatus.CANCELED.value and not (reason and len(reason.strip()) >= 3):
        raise BusinessRuleError("作废合同必须填写原因")
    if status in ACTIVE_STATUSES:
        _ensure_counterparties(db, contract)
    before = {"status": contract.status}
    contract.status = status
    contract.version = int(contract.version or 1) + 1
    if reason:
        contract.remark = (contract.remark or "")[:800] + f"｜{status}：{reason.strip()[:180]}"
    db.flush()
    if status in ACTIVE_STATUSES:
        _on_contract_active(db, contract)
    write_audit(
        db,
        user=user,
        action=f"CONTRACT_{status}",
        target_type="CONTRACT",
        target_id=contract.id,
        before=before,
        after={"status": status, "reason": reason},
    )
    return contract


# ---------------------------------------------------------------- 合同变更
def list_changes(db: Session, ctx: ScopeContext, contract_id: int, limit: int = 100) -> list[ContractChange]:
    get_contract(db, ctx, contract_id)
    return list(
        db.execute(
            select(ContractChange)
            .where(ContractChange.contract_id == contract_id)
            .order_by(ContractChange.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def _change_before(contract: Contract, after: dict[str, Any]) -> dict[str, Any]:
    before: dict[str, Any] = {}
    for field in after:
        value = getattr(contract, field, None)
        if isinstance(value, date):
            before[field] = value.isoformat()
        elif isinstance(value, Decimal):
            before[field] = str(value)
        else:
            before[field] = value
    return before


def _normalize_change_after(change_type: str, after: Any) -> dict[str, Any]:
    if not isinstance(after, dict):
        raise BusinessRuleError("变更内容格式不正确")
    clean: dict[str, Any] = {}
    for field in CHANGE_FIELDS:
        if field not in after or after[field] is None:
            continue
        value = after[field]
        if field == "amount":
            amount = to_decimal(value, field_name="合同金额")
            if amount < 0:
                raise BusinessRuleError("合同金额不能为负数")
            clean[field] = str(amount)
        elif field in DATE_FIELDS:
            parsed = to_date(value)
            clean[field] = parsed.isoformat() if parsed else None
        elif field == "pay_terms":
            clean[field] = _normalize_terms(value)
        else:
            clean[field] = value
    if change_type == "AMOUNT" and "amount" not in clean:
        raise BusinessRuleError("金额变更必须提供变更后金额")
    if change_type == "SCHEDULE" and not any(
        field in clean for field in ("start_date", "end_date", "effective_date", "expiry_date")
    ):
        raise BusinessRuleError("工期变更必须提供变更后的日期")
    if change_type in {"AMOUNT", "SCHEDULE", "CLAUSE"} and not clean:
        raise BusinessRuleError("请提供需要变更的合同字段")
    return clean


def create_change(
    db: Session, user: User, ctx: ScopeContext, contract_id: int, payload: dict[str, Any]
) -> ContractChange:
    contract = get_contract(db, ctx, contract_id)
    if contract.status not in ACTIVE_STATUSES:
        raise BusinessRuleError("仅已签署或执行中的合同可发起变更")
    change_type = str(payload.get("type") or "CLAUSE").upper()
    if change_type not in CHANGE_TYPES:
        raise BusinessRuleError("变更类型非法")
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 2:
        raise BusinessRuleError("请填写变更原因")
    after = {} if change_type == "TERMINATE" else _normalize_change_after(
        change_type, payload.get("after") or {}
    )
    if change_type == "TERMINATE" and contract.status in {"TERMINATED", "CANCELED"}:
        raise BusinessRuleError("合同已终止或作废")
    before = _change_before(contract, after)
    latest = db.execute(
        select(func.coalesce(func.max(ContractChange.version_no), 0)).where(
            ContractChange.contract_id == contract.id
        )
    ).scalar_one()
    effective_date = to_date(payload.get("effective_date"))
    submit_flag = bool(payload.get("submit", True))
    prev_status = contract.status
    change = ContractChange(
        company_id=contract.company_id,
        contract_id=contract.id,
        type=change_type,
        before_json={**before, "__prev_status": prev_status},
        after_json=after,
        reason=reason[:1000],
        status="APPROVING" if submit_flag else "APPROVED",
        effective_date=effective_date,
        applicant_id=user.id,
        version_no=int(latest or 0) + 1,
    )
    db.add(change)
    db.flush()
    if submit_flag:
        contract.status = "CHANGING"
        contract.version = int(contract.version or 1) + 1
        db.flush()
        instance = _start_contract_workflow(db, user, contract, change=change)
        change.instance_id = instance.id
        db.flush()
        write_audit(
            db,
            user=user,
            action="SUBMIT_CONTRACT_CHANGE",
            target_type="CONTRACT",
            target_id=contract.id,
            after={"change_id": change.id, "type": change_type, "before": before, "after": after},
        )
    else:
        change.effective_date = change.effective_date or today()
        _apply_change(db, contract, change)
        write_audit(
            db,
            user=user,
            action="CONTRACT_CHANGE_APPLIED",
            target_type="CONTRACT",
            target_id=contract.id,
            before=before,
            after=after,
        )
    return change


def _apply_change(db: Session, contract: Contract, change: ContractChange) -> None:
    after = change.after_json or {}
    if change.type == "TERMINATE":
        contract.status = ContractStatus.TERMINATED.value
        contract.remark = ((contract.remark or "") + f"｜终止：{change.reason[:180]}")[:1000]
        contract.version = int(contract.version or 1) + 1
        _sync_vendor_project_amount(db, contract)
        return
    if "amount" in after:
        contract.amount = to_decimal(after["amount"], field_name="合同金额")
    if "currency" in after:
        contract.currency = str(after["currency"])[:8] or contract.currency
    if "name" in after:
        contract.name = str(after["name"]).strip()[:255] or contract.name
    if "sign_date" in after:
        contract.sign_date = to_date(after["sign_date"])
    if "start_date" in after:
        contract.start_date = to_date(after["start_date"])
    if "end_date" in after:
        contract.end_date = to_date(after["end_date"])
    if "effective_date" in after:
        contract.effective_date = to_date(after["effective_date"])
    if "expiry_date" in after:
        contract.expiry_date = to_date(after["expiry_date"])
    if "pay_terms" in after:
        contract.pay_terms_json = after["pay_terms"] or []
    if "remark" in after:
        contract.remark = str(after["remark"] or "")[:1000]
    if contract.status == "CHANGING":
        contract.status = "EXECUTING"
    contract.version = int(contract.version or 1) + 1
    _sync_vendor_project_amount(db, contract)


def on_contract_change_approved(db: Session, instance: Any) -> None:
    context = instance.context_json or {}
    change = db.get(ContractChange, int(context.get("change_id") or 0))
    if change is None:
        raise BusinessRuleError("合同变更单不存在")
    contract = db.get(Contract, change.contract_id)
    if contract is None:
        raise BusinessRuleError("合同不存在")
    before = dict(change.before_json or {})
    before.pop("__prev_status", None)
    _apply_change(db, contract, change)
    change.status = "APPROVED"
    change.effective_date = change.effective_date or today()
    db.flush()
    write_audit(
        db,
        user=None,
        action="CONTRACT_CHANGE_APPROVED",
        target_type="CONTRACT",
        target_id=contract.id,
        company_id=contract.company_id,
        before=before,
        after={**dict(change.after_json or {}), "type": change.type, "reason": change.reason},
    )
    notify_with_email(
        db,
        company_id=contract.company_id,
        user_ids=[uid for uid in (contract.owner_user_id, instance.initiator_id) if uid],
        title=f"合同变更通过：{contract.no}",
        content=f"合同 {contract.no} 的{change.type}变更已审批通过并生效。",
        type="APPROVAL",
        biz_type="CONTRACT",
        biz_id=contract.id,
        link=f"/contracts/{contract.id}",
        email=False,
    )


def on_contract_change_rejected(db: Session, instance: Any) -> None:
    context = instance.context_json or {}
    change = db.get(ContractChange, int(context.get("change_id") or 0))
    if change is None:
        return
    contract = db.get(Contract, change.contract_id)
    if contract is None:
        return
    change.status = "REJECTED"
    if contract.status == "CHANGING":
        prev = (change.before_json or {}).get("__prev_status") or "EXECUTING"
        contract.status = prev
        contract.version = int(contract.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=None,
        action="CONTRACT_CHANGE_REJECTED",
        target_type="CONTRACT",
        target_id=contract.id,
        company_id=contract.company_id,
        after={"change_id": change.id, "status": change.status},
    )
    notify_with_email(
        db,
        company_id=contract.company_id,
        user_ids=[uid for uid in (instance.initiator_id,) if uid],
        title=f"合同变更被驳回：{contract.no}",
        content=f"合同 {contract.no} 的变更申请未通过审批，合同保持原值。",
        type="APPROVAL",
        biz_type="CONTRACT",
        biz_id=contract.id,
        link=f"/contracts/{contract.id}",
        email=False,
    )


# ---------------------------------------------------------------- 附件
def list_attachments(db: Session, ctx: ScopeContext, contract_id: int) -> list[ContractAttachment]:
    get_contract(db, ctx, contract_id)
    return list(
        db.execute(
            select(ContractAttachment)
            .where(ContractAttachment.contract_id == contract_id)
            .order_by(ContractAttachment.id.desc())
        )
        .scalars()
        .all()
    )


def add_attachment(
    db: Session, user: User, ctx: ScopeContext, contract_id: int, payload: dict[str, Any]
) -> ContractAttachment:
    contract = get_contract(db, ctx, contract_id)
    if contract.status == ContractStatus.ARCHIVED.value:
        raise BusinessRuleError("已归档合同不能新增附件")
    if contract.status == ContractStatus.CANCELED.value:
        raise BusinessRuleError("已作废合同不能新增附件")
    file_id = payload.get("file_id")
    if not file_id:
        raise BusinessRuleError("请上传附件文件")
    files = ensure_files(db, [int(file_id)], user.company_id)
    if not files:
        raise BusinessRuleError("附件文件不存在")
    item = ContractAttachment(
        company_id=contract.company_id,
        contract_id=contract.id,
        type=str(payload.get("type") or "正本")[:32],
        file_id=int(files[0]),
        version=int(payload.get("version") or 1),
        uploaded_by=user.id,
    )
    db.add(item)
    db.flush()
    if item.type == "正本":
        contract.file_id = item.file_id
    write_audit(
        db,
        user=user,
        action="ADD_CONTRACT_ATTACHMENT",
        target_type="CONTRACT",
        target_id=contract.id,
        after={"attachment_id": item.id, "type": item.type, "file_id": item.file_id},
    )
    return item


# ---------------------------------------------------------------- 付款计划 / 项目分摊
def list_payment_plans(db: Session, ctx: ScopeContext, contract_id: int) -> list[ContractPaymentPlan]:
    get_contract(db, ctx, contract_id)
    return list(
        db.execute(
            select(ContractPaymentPlan)
            .where(ContractPaymentPlan.contract_id == contract_id)
            .order_by(ContractPaymentPlan.seq, ContractPaymentPlan.id)
        )
        .scalars()
        .all()
    )


def list_contract_projects(db: Session, ctx: ScopeContext, contract_id: int) -> list[ContractProject]:
    get_contract(db, ctx, contract_id)
    return list(
        db.execute(
            select(ContractProject)
            .where(ContractProject.contract_id == contract_id)
            .order_by(ContractProject.id)
        )
        .scalars()
        .all()
    )


def add_contract_project(
    db: Session, user: User, ctx: ScopeContext, contract_id: int, payload: dict[str, Any]
) -> ContractProject:
    contract = get_contract(db, ctx, contract_id)
    if contract.status == ContractStatus.CANCELED.value:
        raise BusinessRuleError("已作废合同不能新增项目分摊")
    if contract.status in TERMINAL_STATUSES:
        raise BusinessRuleError("已终止或归档的合同不能新增项目分摊")
    project = _validate_project(db, ctx, int(payload.get("project_id") or 0))
    if project is None:
        raise BusinessRuleError("请选择项目")
    amount = to_decimal(payload.get("amount_allocated"), field_name="分摊金额")
    if amount < 0:
        raise BusinessRuleError("分摊金额不能为负数")
    others = list(
        db.execute(
            select(ContractProject).where(
                ContractProject.contract_id == contract.id, ContractProject.project_id != project.id
            )
        )
        .scalars()
        .all()
    )
    allocated = sum((Decimal(str(row.amount_allocated or 0)) for row in others), Decimal("0.00")) + amount
    if allocated > Decimal(str(contract.amount or 0)) + AMOUNT_TOLERANCE:
        raise BusinessRuleError("项目分摊金额合计不得超过合同金额")
    row = db.execute(
        select(ContractProject).where(
            ContractProject.contract_id == contract.id, ContractProject.project_id == project.id
        )
    ).scalar_one_or_none()
    is_main = bool(payload.get("is_main"))
    if row is None:
        row = ContractProject(
            company_id=contract.company_id,
            contract_id=contract.id,
            project_id=project.id,
            is_main=is_main,
            amount_allocated=amount,
            remark=str(payload.get("remark") or "")[:255] or None,
        )
        db.add(row)
    else:
        row.amount_allocated = amount
        row.is_main = is_main or row.is_main
        if payload.get("remark") is not None:
            row.remark = str(payload.get("remark") or "")[:255] or None
    if is_main or payload.get("remark") == "__main__":
        for other in others:
            other.is_main = False
        row.is_main = True
        contract.main_project_id = project.id
        if not contract.project_id:
            contract.project_id = project.id
    db.flush()
    write_audit(
        db,
        user=user,
        action="ADD_CONTRACT_PROJECT",
        target_type="CONTRACT",
        target_id=contract.id,
        after={"project_id": project.id, "amount_allocated": str(amount), "is_main": row.is_main},
    )
    return row


# ---------------------------------------------------------------- 供应商兼容接口
def list_vendor_projects(db: Session, ctx: ScopeContext, vendor_id: int, limit: int = 200) -> list[VendorProject]:
    vendor = db.get(Vendor, vendor_id)
    if vendor is None or vendor.company_id != ctx.company_id:
        raise NotFoundError("供应商不存在")
    return list(
        db.execute(
            select(VendorProject)
            .where(VendorProject.vendor_id == vendor_id)
            .order_by(VendorProject.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def bind_project(db: Session, user: User, ctx: ScopeContext, vendor_id: int, payload: dict[str, Any]) -> VendorProject:
    vendor = _validate_vendor(db, ctx.company_id, vendor_id)
    project = _validate_project(db, ctx, int(payload.get("project_id") or 0))
    if project is None:
        raise BusinessRuleError("请选择项目")
    contract_id = payload.get("contract_id")
    if contract_id:
        contract = get_contract(db, ctx, int(contract_id))
        if contract.vendor_id != vendor.id:
            raise BusinessRuleError("合同不属于该供应商")
    exists = db.execute(
        select(VendorProject).where(
            VendorProject.vendor_id == vendor.id,
            VendorProject.project_id == project.id,
            VendorProject.contract_id == (int(contract_id) if contract_id else None),
        )
    ).scalar_one_or_none()
    if exists:
        raise BusinessRuleError("该供应商已关联此项目/合同")
    row = VendorProject(
        company_id=vendor.company_id,
        vendor_id=vendor.id,
        project_id=project.id,
        contract_id=int(contract_id) if contract_id else None,
        role=str(payload.get("role") or "分包商")[:64],
        contract_amount=to_decimal(payload.get("contract_amount"), field_name="合同额"),
        paid_amount=Decimal("0"),
        settled_amount=Decimal("0"),
        score=vendor.score,
    )
    db.add(row)
    db.flush()
    write_audit(
        db,
        user=user,
        action="BIND_VENDOR_PROJECT",
        target_type="VENDOR",
        target_id=vendor.id,
        after={"project_id": project.id, "contract_id": row.contract_id},
    )
    return row


# ---------------------------------------------------------------- 风险与到期
def contract_risks(db: Session, ctx: ScopeContext, warning_days: int = 45) -> list[dict]:
    """合同到期 + 已付超合同额风险。"""
    deadline = today() + timedelta(days=warning_days)
    contracts = list(
        db.execute(_base_query(ctx).where(Contract.status.in_(list(ACTIVE_STATUSES)))).scalars().all()
    )
    risks: list[dict] = []
    contract_ids = [contract.id for contract in contracts]
    paid_map: dict[int, Decimal] = {}
    if contract_ids:
        rows = db.execute(
            select(Payment.contract_id, func.coalesce(func.sum(Payment.amount), 0))
            .where(Payment.contract_id.in_(contract_ids), Payment.status == "PAID")
            .group_by(Payment.contract_id)
        ).all()
        paid_map = {int(contract_id): Decimal(str(total or 0)) for contract_id, total in rows}
    for contract in contracts:
        expiry = contract.expiry_date or contract.end_date
        if expiry and expiry <= deadline:
            days = (expiry - today()).days
            risks.append(
                {
                    "type": "CONTRACT_EXPIRING" if days >= 0 else "CONTRACT_EXPIRED",
                    "level": "HIGH" if days < 15 else "MEDIUM",
                    "vendor_id": contract.vendor_id,
                    "customer_id": contract.customer_id,
                    "contract_id": contract.id,
                    "contract_no": contract.no,
                    "message": f"合同 {contract.no} 将于 {expiry} 到期（剩余 {days} 天）",
                    "days": days,
                }
            )
        paid = paid_map.get(contract.id, Decimal("0"))
        if contract.amount > 0 and paid > contract.amount:
            risks.append(
                {
                    "type": "PAYMENT_OVERRUN",
                    "level": "HIGH",
                    "vendor_id": contract.vendor_id,
                    "customer_id": contract.customer_id,
                    "contract_id": contract.id,
                    "contract_no": contract.no,
                    "message": f"合同 {contract.no} 已付 {paid} 超过合同额 {contract.amount}",
                }
            )
    return risks


def mark_expired(db: Session) -> int:
    """定时任务：把已到期且仍有效的合同标记 EXPIRED。"""
    rows = db.execute(
        select(Contract).where(
            Contract.status.in_(list(ACTIVE_STATUSES)),
            func.coalesce(Contract.expiry_date, Contract.end_date).is_not(None),
            func.coalesce(Contract.expiry_date, Contract.end_date) < today(),
        )
    ).scalars()
    count = 0
    for contract in rows:
        contract.status = ContractStatus.EXPIRED.value
        contract.version = int(contract.version or 1) + 1
        count += 1
    if count:
        db.flush()
    return count


# ---------------------------------------------------------------- 到期与付款计划提醒
def scan_contract_todos(
    db: Session, company_id: int | None = None, ahead_days: int = 30, plan_ahead_days: int = 7
) -> dict[str, Any]:
    """定时扫描合同到期（提前 ahead_days 天）与付款计划到期（提前 plan_ahead_days 天），生成待办并通知负责人与财务。"""
    expiry_deadline = today() + timedelta(days=max(ahead_days, 0))
    plan_deadline = today() + timedelta(days=max(plan_ahead_days, 0))
    stmt = select(Contract).where(Contract.status.in_(list(ACTIVE_STATUSES)))
    if company_id:
        stmt = stmt.where(Contract.company_id == company_id)
    contracts = list(db.execute(stmt).scalars().all())
    created: list[dict[str, Any]] = []

    def _ensure_todo(contract: Contract, todo_type: str, title: str, due: date) -> bool:
        exists = db.execute(
            select(ContractTodo.id).where(
                ContractTodo.contract_id == contract.id,
                ContractTodo.type == todo_type,
                ContractTodo.due_date == due,
            )
        ).first()
        if exists is not None:
            return False
        db.add(
            ContractTodo(
                company_id=contract.company_id,
                contract_id=contract.id,
                type=todo_type,
                title=title[:255],
                due_date=due,
                status="OPEN",
                notified=True,
                notified_at=now(),
            )
        )
        return True

    for contract in contracts:
        expiry = contract.expiry_date or contract.end_date
        if expiry and today() <= expiry <= expiry_deadline:
            created_row = _ensure_todo(
                contract, "EXPIRY", f"合同 {contract.no} 将于 {expiry} 到期", expiry
            )
            if created_row:
                created.append({"contract_id": contract.id, "type": "EXPIRY", "due_date": expiry.isoformat()})
                _notify_contract_todo(db, contract, f"合同到期提醒：{contract.no}（{expiry}）")
        plans = list(
            db.execute(
                select(ContractPaymentPlan).where(
                    ContractPaymentPlan.contract_id == contract.id,
                    ContractPaymentPlan.status.in_(
                        [PlanStatus.UNPAID.value, PlanStatus.PARTIAL.value, PlanStatus.OVERDUE.value]
                    ),
                    ContractPaymentPlan.plan_date.is_not(None),
                    ContractPaymentPlan.plan_date >= today(),
                    ContractPaymentPlan.plan_date <= plan_deadline,
                )
            )
            .scalars()
            .all()
        )
        for plan in plans:
            if plan.plan_date is None:
                continue
            title = f"合同 {contract.no} 付款计划「{plan.name}」将于 {plan.plan_date} 到期"
            if _ensure_todo(contract, "PAYMENT_PLAN", title, plan.plan_date):
                created.append(
                    {
                        "contract_id": contract.id,
                        "type": "PAYMENT_PLAN",
                        "plan_id": plan.id,
                        "due_date": str(plan.plan_date),
                    }
                )
                _notify_contract_todo(db, contract, title)
    db.flush()
    return {"count": len(created), "items": created}


def _notify_contract_todo(db: Session, contract: Contract, title: str) -> None:
    user_ids: list[int] = []
    if contract.owner_user_id:
        user_ids.append(contract.owner_user_id)
    finance_users = users_by_role(db, contract.company_id, "FINANCE")
    user_ids.extend(user.id for user in finance_users if user.id not in user_ids)
    notify_with_email(
        db,
        company_id=contract.company_id,
        user_ids=user_ids,
        title=title,
        content=f"合同 {contract.no}（{contract.name}）存在待办事项：{title}",
        type="ALERT",
        biz_type="CONTRACT",
        biz_id=contract.id,
        link=f"/contracts/{contract.id}",
        email=False,
    )


# ---------------------------------------------------------------- 项目维度合同汇总
def project_contract_summary(db: Session, project_id: int) -> dict[str, Any]:
    """项目详情合同页签：销售/采购合同额、已收/已付、执行率。"""
    project = db.get(Project, project_id)
    if project is None:
        return {
            "project_id": project_id,
            "sale_amount": 0.0,
            "purchase_amount": 0.0,
            "received_amount": 0.0,
            "paid_amount": 0.0,
            "sale_exec_ratio": 0.0,
            "purchase_exec_ratio": 0.0,
            "contracts": [],
        }
    contract_ids = set(
        db.execute(select(ContractProject.contract_id).where(ContractProject.project_id == project_id)).scalars()
    )
    stmt = select(Contract).where(
        Contract.company_id == project.company_id,
        or_(
            Contract.project_id == project_id,
            Contract.main_project_id == project_id,
            Contract.id.in_(contract_ids or {0}),
        ),
    )
    contracts = list(db.execute(stmt.order_by(Contract.id.desc())).scalars().all())
    sale_amount = Decimal("0.00")
    purchase_amount = Decimal("0.00")
    received = Decimal("0.00")
    paid = Decimal("0.00")
    items: list[dict[str, Any]] = []
    for contract in contracts:
        amount = Decimal(str(contract.amount or 0))
        if contract.category == "SALE":
            sale_amount += amount
        elif contract.category == "PURCHASE":
            purchase_amount += amount
        contract_received = Decimal(
            str(
                db.execute(
                    select(func.coalesce(func.sum(ContractPaymentPlan.settled_amount), 0)).where(
                        ContractPaymentPlan.contract_id == contract.id,
                        ContractPaymentPlan.direction == "RECEIVE",
                    )
                ).scalar_one()
                or 0
            )
        )
        contract_paid = Decimal(
            str(
                db.execute(
                    select(func.coalesce(func.sum(Payment.amount), 0)).where(
                        Payment.contract_id == contract.id, Payment.status == "PAID"
                    )
                ).scalar_one()
                or 0
            )
        )
        received += contract_received
        paid += contract_paid
        if amount and contract.category == "PURCHASE":
            exec_ratio = round(float(contract_paid / amount * 100), 2)
        elif amount and contract.category == "SALE":
            exec_ratio = round(float(contract_received / amount * 100), 2)
        else:
            exec_ratio = 0.0
        items.append(
            {
                "id": contract.id,
                "no": contract.no,
                "name": contract.name,
                "category": contract.category,
                "status": contract.status,
                "amount": float(amount),
                "received": float(contract_received),
                "paid": float(contract_paid),
                "exec_ratio": exec_ratio,
            }
        )
    return {
        "project_id": project_id,
        "sale_amount": float(sale_amount),
        "purchase_amount": float(purchase_amount),
        "received_amount": float(received),
        "paid_amount": float(paid),
        "sale_exec_ratio": round(float(received / sale_amount * 100), 2) if sale_amount else 0.0,
        "purchase_exec_ratio": round(float(paid / purchase_amount * 100), 2) if purchase_amount else 0.0,
        "contracts": items,
    }


def project_close_blockers(db: Session, project_id: int) -> list[str]:
    """项目收尾校验：主销售合同须结算/质保金到期，关联采购合同须结清。"""
    blockers: list[str] = []
    contracts = list(
        db.execute(
            select(Contract).where(
                Contract.project_id == project_id,
                Contract.status.notin_(list(TERMINAL_STATUSES) + ["COMPLETED", "EXPIRED"]),
            )
        )
        .scalars()
        .all()
    )
    for contract in contracts:
        if contract.category == "SALE":
            pending = list(
                db.execute(
                    select(ContractPaymentPlan).where(
                        ContractPaymentPlan.contract_id == contract.id,
                        ContractPaymentPlan.status != PlanStatus.PAID.value,
                    )
                )
                .scalars()
                .all()
            )
            if pending:
                unsettled = sum((Decimal(str(row.amount or 0)) for row in pending), Decimal("0.00"))
                blockers.append(
                    f"销售合同 {contract.no} 尚有 {len(pending)} 期款未结算（待结算 {unsettled} 元）"
                )
        elif contract.category == "PURCHASE":
            unpaid = int(
                db.execute(
                    select(func.count(Payment.id)).where(
                        Payment.contract_id == contract.id, Payment.status != "PAID"
                    )
                ).scalar_one()
            )
            plans_pending = int(
                db.execute(
                    select(func.count(ContractPaymentPlan.id)).where(
                        ContractPaymentPlan.contract_id == contract.id,
                        ContractPaymentPlan.status != PlanStatus.PAID.value,
                    )
                ).scalar_one()
            )
            if unpaid:
                blockers.append(f"采购合同 {contract.no} 存在 {unpaid} 笔未付款")
            elif plans_pending:
                blockers.append(f"采购合同 {contract.no} 尚有 {plans_pending} 期付款计划未结清")
    return blockers
