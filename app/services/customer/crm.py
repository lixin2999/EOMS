"""客户管理（CRM）：档案、联系人、标签、跟进、信用、交接/公海、黑名单、评价投诉与 360° 视图。"""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, delete, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.pagination import PageParams
from app.core.scope import ScopeContext, scope_condition
from app.core.security import decrypt_text, encrypt_text
from app.models.contract import ContractParty
from app.models.customer import (
    CustomerComplaint,
    CustomerContact,
    CustomerCredit,
    CustomerFollow,
    CustomerHandover,
    CustomerSatisfaction,
    CustomerTag,
    CustomerTagRel,
)
from app.models.enums import CustomerLevel, CustomerStatus, CustomerType
from app.models.finance import Receipt, Receivable, RevenueConfirm
from app.models.iam import User
from app.models.platform import Customer
from app.models.project import Project
from app.models.vendor import Contract
from app.models.workflow import WorkflowInstance
from app.services.common import company_code, ensure_files
from app.services.cost import receivable as receivable_service
from app.services.iam.audit import snapshot, write_audit
from app.services.iam.notification import notify_with_email
from app.utils.datetime import now, to_date, today
from app.utils.money import to_decimal
from app.utils.numbering import next_no
from app.workflow import engine

CUSTOMER_TYPES = {item.value for item in CustomerType}
CUSTOMER_STATUSES = {item.value for item in CustomerStatus}
CUSTOMER_LEVELS = {item.value for item in CustomerLevel}
FOLLOW_WAYS = {"VISIT", "PHONE", "MEETING", "EMAIL", "WECHAT", "OTHER"}
# 关键资料变更需审批（走 CUSTOMER_CHANGE 流程）
APPROVAL_FIELDS = {"name", "tax_no", "type", "level", "credit_limit", "payment_term_days"}
ALLOWED_CHANGE_FIELDS = APPROVAL_FIELDS | {"status"}
DORMANT_DAYS = 180
SENSITIVE_VIEW_PERMISSION = "customer:contact:view_plain"


# ---------------------------------------------------------------- 查询与作用域
def _base_query(ctx: ScopeContext) -> Select:
    stmt = select(Customer)
    condition = scope_condition(ctx, Customer, dept_attr="dept_id", project_attr=None, creator_attr="owner_user_id")
    return stmt.where(condition) if condition is not None else stmt


def list_customers(
    db: Session,
    ctx: ScopeContext,
    params: PageParams,
    *,
    status: str | None = None,
    level: str | None = None,
    customer_type: str | None = None,
    owner_user_id: int | None = None,
    industry: str | None = None,
    tag: str | None = None,
    keyword: str | None = None,
) -> dict:
    stmt = _base_query(ctx)
    if status:
        stmt = stmt.where(Customer.status == status)
    if level:
        stmt = stmt.where(Customer.level == level)
    if customer_type:
        stmt = stmt.where(Customer.type == customer_type)
    if owner_user_id:
        stmt = stmt.where(Customer.owner_user_id == owner_user_id)
    if industry:
        stmt = stmt.where(Customer.industry == industry)
    if tag:
        tag_name = str(tag).strip()
        tag_ids = select(CustomerTag.id).where(
            CustomerTag.company_id == ctx.company_id, CustomerTag.name == tag_name
        )
        if tag_name.isdigit():
            tag_ids = select(CustomerTag.id).where(
                CustomerTag.company_id == ctx.company_id,
                or_(CustomerTag.name == tag_name, CustomerTag.id == int(tag_name)),
            )
        stmt = stmt.where(
            Customer.id.in_(
                select(CustomerTagRel.customer_id).where(CustomerTagRel.tag_id.in_(tag_ids))
            )
        )
    if keyword:
        stmt = stmt.where(
            or_(
                Customer.name.like(f"%{keyword}%"),
                Customer.code.like(f"%{keyword}%"),
                Customer.short_name.like(f"%{keyword}%"),
            )
        )
    stmt = stmt.order_by(Customer.id.desc())
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one())
    items = list(db.execute(stmt.limit(params.page_size).offset(params.offset)).scalars().all())
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


def get_customer(db: Session, ctx: ScopeContext, customer_id: int) -> Customer:
    customer = db.execute(_base_query(ctx).where(Customer.id == customer_id)).scalar_one_or_none()
    if customer is None:
        raise NotFoundError("客户不存在或无权访问")
    return customer


def pool_customers(db: Session, ctx: ScopeContext, params: PageParams, *, keyword: str | None = None) -> dict:
    """公海客户：无负责人且未拉黑的活跃/休眠客户。"""
    stmt = select(Customer).where(
        Customer.company_id == ctx.company_id,
        Customer.owner_user_id.is_(None),
        Customer.status != CustomerStatus.BLACKLIST.value,
    )
    if keyword:
        stmt = stmt.where(Customer.name.like(f"%{keyword}%"))
    stmt = stmt.order_by(Customer.id.desc())
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one())
    items = list(db.execute(stmt.limit(params.page_size).offset(params.offset)).scalars().all())
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


def _check_user(db: Session, user_id: int | None, company_id: int, label: str = "指定人员") -> User | None:
    if not user_id:
        return None
    user = db.get(User, int(user_id))
    if user is None or user.company_id != company_id or user.status != "ACTIVE":
        raise BusinessRuleError(f"{label}不存在或已停用")
    return user


def _phone_hash(phone: str) -> str:
    return hashlib.sha256(phone.strip().encode("utf-8")).hexdigest()


def _normalize_tax_no(value: Any) -> str | None:
    text = str(value or "").strip().upper()
    return text[:64] or None


def similar_customers(
    db: Session, company_id: int, name: str, *, exclude_id: int | None = None, limit: int = 5
) -> list[Customer]:
    keyword = (name or "").strip()
    if not keyword:
        return []
    stmt = select(Customer).where(Customer.company_id == company_id)
    if exclude_id:
        stmt = stmt.where(Customer.id != exclude_id)
    prefix = keyword[:4]
    stmt = stmt.where(or_(Customer.name == keyword, Customer.name.like(f"%{prefix}%")))
    stmt = stmt.order_by(Customer.id.desc()).limit(limit)
    return list(db.execute(stmt).scalars().all())


def find_duplicates(
    db: Session,
    company_id: int,
    *,
    name: str,
    tax_no: str | None = None,
    phone: str | None = None,
    customer_type: str = "ENTERPRISE",
    exclude_id: int | None = None,
) -> list[dict[str, Any]]:
    """建档查重：名称/统一社会信用代码/个人客户姓名+手机号哈希精确匹配，名称前缀模糊提示。"""
    rows: dict[int, dict[str, Any]] = {}
    name = (name or "").strip()
    if name:
        stmt = select(Customer).where(Customer.company_id == company_id, Customer.name == name)
        if exclude_id:
            stmt = stmt.where(Customer.id != exclude_id)
        for item in db.execute(stmt).scalars().all():
            rows[item.id] = {"id": item.id, "name": item.name, "code": item.code, "match": "SAME_NAME"}
    tax_no = _normalize_tax_no(tax_no)
    if tax_no:
        stmt = select(Customer).where(Customer.tax_no == tax_no)
        if exclude_id:
            stmt = stmt.where(Customer.id != exclude_id)
        for item in db.execute(stmt).scalars().all():
            rows[item.id] = {"id": item.id, "name": item.name, "code": item.code, "match": "SAME_TAX_NO"}
    phone = (phone or "").strip()
    if phone and (customer_type == CustomerType.PERSON.value or customer_type == "PERSON"):
        stmt = select(Customer).where(Customer.company_id == company_id, Customer.phone_hash == _phone_hash(phone))
        if exclude_id:
            stmt = stmt.where(Customer.id != exclude_id)
        for item in db.execute(stmt).scalars().all():
            rows[item.id] = {"id": item.id, "name": item.name, "code": item.code, "match": "SAME_PHONE"}
    for item in similar_customers(db, company_id, name, exclude_id=exclude_id, limit=5):
        rows.setdefault(item.id, {"id": item.id, "name": item.name, "code": item.code, "match": "SIMILAR"})
    return list(rows.values())


# ---------------------------------------------------------------- 建档与资料
def _get_or_create_tags(db: Session, company_id: int, names: list[str]) -> list[CustomerTag]:
    result: list[CustomerTag] = []
    seen: set[str] = set()
    for raw in names or []:
        name = str(raw or "").strip()[:64]
        if not name or name in seen:
            continue
        seen.add(name)
        tag = db.execute(
            select(CustomerTag).where(CustomerTag.company_id == company_id, CustomerTag.name == name)
        ).scalar_one_or_none()
        if tag is None:
            tag = CustomerTag(company_id=company_id, name=name, type="CUSTOM")
            db.add(tag)
            db.flush()
        result.append(tag)
    return result


def set_tags(db: Session, customer: Customer, names: list[str], user: User | None = None) -> list[str]:
    tags = _get_or_create_tags(db, customer.company_id, names)
    db.execute(delete(CustomerTagRel).where(CustomerTagRel.customer_id == customer.id))
    for tag in tags:
        db.add(CustomerTagRel(company_id=customer.company_id, customer_id=customer.id, tag_id=tag.id))
    db.flush()
    if user is not None:
        write_audit(
            db,
            user=user,
            action="SET_CUSTOMER_TAGS",
            target_type="CUSTOMER",
            target_id=customer.id,
            after={"tags": [tag.name for tag in tags]},
        )
    return [tag.name for tag in tags]


def customer_tags(db: Session, customer_id: int) -> list[str]:
    rows = db.execute(
        select(CustomerTag.name)
        .join(CustomerTagRel, CustomerTagRel.tag_id == CustomerTag.id)
        .where(CustomerTagRel.customer_id == customer_id)
        .order_by(CustomerTag.id)
    ).scalars()
    return [str(name) for name in rows if name]


def list_tags(db: Session, ctx: ScopeContext) -> list[CustomerTag]:
    return list(
        db.execute(
            select(CustomerTag).where(CustomerTag.company_id == ctx.company_id).order_by(CustomerTag.id)
        )
        .scalars()
        .all()
    )


def create_tag(db: Session, user: User, ctx: ScopeContext, payload: dict[str, Any]) -> CustomerTag:
    name = str(payload.get("name") or "").strip()[:64]
    if not name:
        raise BusinessRuleError("标签名称不能为空")
    tag_type = str(payload.get("type") or "CUSTOM").strip().upper()[:32] or "CUSTOM"
    exists = db.execute(
        select(CustomerTag.id).where(CustomerTag.company_id == user.company_id, CustomerTag.name == name)
    ).first()
    if exists is not None:
        raise ConflictError("标签已存在")
    tag = CustomerTag(company_id=user.company_id, name=name, type=tag_type)
    db.add(tag)
    db.flush()
    write_audit(
        db,
        user=user,
        action="CREATE_CUSTOMER_TAG",
        target_type="CUSTOMER_TAG",
        target_id=tag.id,
        after={"name": name},
    )
    return tag


def create_customer(db: Session, user: User, ctx: ScopeContext, payload: dict[str, Any]) -> Customer:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise BusinessRuleError("客户名称不能为空")
    customer_type = str(payload.get("type") or CustomerType.ENTERPRISE.value)
    if customer_type not in CUSTOMER_TYPES:
        raise BusinessRuleError("客户类型非法")
    level = str(payload.get("level") or "B")
    if level not in CUSTOMER_LEVELS:
        raise BusinessRuleError("客户等级非法")
    status = str(payload.get("status") or CustomerStatus.ACTIVE.value)
    if status not in {CustomerStatus.LEAD.value, CustomerStatus.ACTIVE.value}:
        raise BusinessRuleError("新建客户状态只能为潜在或活跃")
    tax_no = _normalize_tax_no(payload.get("tax_no"))
    if tax_no:
        exists = db.execute(select(Customer.id).where(Customer.tax_no == tax_no)).first()
        if exists is not None:
            raise ConflictError("统一社会信用代码已存在")
    exists_name = db.execute(
        select(Customer.id).where(Customer.company_id == user.company_id, Customer.name == name)
    ).first()
    if exists_name is not None:
        raise ConflictError("客户名称已存在")
    phone = str(payload.get("phone") or "").strip()
    phone_hash = _phone_hash(phone) if phone else None
    if customer_type == CustomerType.PERSON.value and phone_hash:
        dup = db.execute(
            select(Customer.id).where(
                Customer.company_id == user.company_id, Customer.phone_hash == phone_hash, Customer.name == name
            )
        ).first()
        if dup is not None:
            raise ConflictError("该个人客户已存在（姓名+手机号重复）")
    owner = _check_user(db, payload.get("owner_user_id") or user.id, user.company_id, "客户负责人")
    assert owner is not None
    dept_id = payload.get("dept_id") or owner.dept_id or user.dept_id
    credit_limit = to_decimal(payload.get("credit_limit"), field_name="信用额度")
    if credit_limit < 0:
        raise BusinessRuleError("信用额度不能为负数")
    term_days = int(payload.get("payment_term_days") or 0)
    if term_days < 0 or term_days > 3650:
        raise BusinessRuleError("账期天数取值非法")
    customer = Customer(
        company_id=user.company_id,
        code=next_no(db, "CUS", company_code=company_code(db, user.company_id), period=str(today().year)),
        name=name[:128],
        short_name=(payload.get("short_name") or "")[:128] or None,
        type=customer_type,
        industry=(payload.get("industry") or "")[:64] or None,
        scale=(payload.get("scale") or "")[:32] or None,
        tax_no=tax_no,
        reg_address=(payload.get("reg_address") or "")[:255] or None,
        website=(payload.get("website") or "")[:255] or None,
        source=(payload.get("source") or "")[:64] or None,
        level=level,
        status=status,
        owner_user_id=owner.id,
        dept_id=dept_id,
        credit_limit=credit_limit,
        payment_term_days=term_days,
        intro=(payload.get("intro") or "")[:2000] or None,
        contact=(payload.get("contact") or "")[:64] or None,
        phone_enc=encrypt_text(phone) if phone else None,
        phone_hash=phone_hash,
        email=(payload.get("email") or "")[:128] or None,
        address=(payload.get("address") or "")[:255] or None,
        creator_id=user.id,
    )
    db.add(customer)
    db.flush()
    db.add(
        CustomerCredit(
            company_id=customer.company_id,
            customer_id=customer.id,
            credit_limit=credit_limit,
            used_amount=Decimal("0.00"),
            overdue_amount=Decimal("0.00"),
            overdue_days=0,
            risk_level="LOW",
            updated_by=user.id,
        )
    )
    if payload.get("tags"):
        set_tags(db, customer, list(payload.get("tags") or []))
    db.flush()
    write_audit(
        db,
        user=user,
        action="CREATE_CUSTOMER",
        target_type="CUSTOMER",
        target_id=customer.id,
        after=snapshot(customer),
    )
    return customer


def _apply_profile_changes(
    db: Session,
    customer: Customer,
    changes: dict[str, Any],
    *,
    allow_status: bool = False,
) -> None:
    """把经过校验的资料字段写入客户主档（供直接修改与审批回调复用）。"""
    if "name" in changes and changes["name"] is not None:
        name = str(changes["name"]).strip()
        if not name:
            raise BusinessRuleError("客户名称不能为空")
        dup = db.execute(
            select(Customer.id).where(
                Customer.company_id == customer.company_id,
                Customer.name == name,
                Customer.id != customer.id,
            )
        ).first()
        if dup is not None:
            raise ConflictError("客户名称已存在")
        customer.name = name[:128]
    if "short_name" in changes:
        customer.short_name = (str(changes["short_name"] or "")[:128]) or None
    if "type" in changes and changes["type"] is not None:
        if changes["type"] not in CUSTOMER_TYPES:
            raise BusinessRuleError("客户类型非法")
        customer.type = str(changes["type"])
    if "industry" in changes:
        customer.industry = (str(changes["industry"] or "")[:64]) or None
    if "scale" in changes:
        customer.scale = (str(changes["scale"] or "")[:32]) or None
    if "tax_no" in changes:
        tax_no = _normalize_tax_no(changes["tax_no"])
        if tax_no:
            dup = db.execute(
                select(Customer.id).where(Customer.tax_no == tax_no, Customer.id != customer.id)
            ).first()
            if dup is not None:
                raise ConflictError("统一社会信用代码已存在")
        customer.tax_no = tax_no
    if "reg_address" in changes:
        customer.reg_address = (str(changes["reg_address"] or "")[:255]) or None
    if "website" in changes:
        customer.website = (str(changes["website"] or "")[:255]) or None
    if "source" in changes:
        customer.source = (str(changes["source"] or "")[:64]) or None
    if "level" in changes and changes["level"] is not None:
        if changes["level"] not in CUSTOMER_LEVELS:
            raise BusinessRuleError("客户等级非法")
        customer.level = str(changes["level"])
    if "credit_limit" in changes and changes["credit_limit"] is not None:
        value = to_decimal(changes["credit_limit"], field_name="信用额度")
        if value < 0:
            raise BusinessRuleError("信用额度不能为负数")
        customer.credit_limit = value
    if "payment_term_days" in changes and changes["payment_term_days"] is not None:
        days = int(changes["payment_term_days"])
        if days < 0 or days > 3650:
            raise BusinessRuleError("账期天数取值非法")
        customer.payment_term_days = days
    if "intro" in changes:
        customer.intro = (str(changes["intro"] or "")[:2000]) or None
    if "contact" in changes:
        customer.contact = (str(changes["contact"] or "")[:64]) or None
    if "email" in changes:
        customer.email = (str(changes["email"] or "")[:128]) or None
    if "address" in changes:
        customer.address = (str(changes["address"] or "")[:255]) or None
    if "dept_id" in changes:
        customer.dept_id = int(changes["dept_id"]) if changes["dept_id"] else customer.dept_id
    if allow_status and "status" in changes and changes["status"]:
        status = str(changes["status"])
        if status not in CUSTOMER_STATUSES:
            raise BusinessRuleError("客户状态非法")
        customer.status = status


def _sync_credit_row(db: Session, customer: Customer, user_id: int | None = None) -> None:
    row = db.execute(select(CustomerCredit).where(CustomerCredit.customer_id == customer.id)).scalar_one_or_none()
    if row is None:
        db.add(
            CustomerCredit(
                company_id=customer.company_id,
                customer_id=customer.id,
                credit_limit=customer.credit_limit,
                used_amount=Decimal("0.00"),
                overdue_amount=Decimal("0.00"),
                overdue_days=0,
                risk_level="LOW",
                updated_by=user_id,
            )
        )
    else:
        row.credit_limit = customer.credit_limit
        row.updated_by = user_id or row.updated_by
    db.flush()


def update_customer(db: Session, user: User, ctx: ScopeContext, customer_id: int, payload: dict[str, Any]) -> Customer:
    customer = get_customer(db, ctx, customer_id)
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户不能修改，请先解除黑名单")
    expected = payload.get("version")
    if expected is not None and int(expected) != int(customer.version or 1):
        raise ConflictError("客户资料已被修改，请刷新后重试")
    before = snapshot(customer)
    incoming: dict[str, Any] = {}
    for field in (
        "name",
        "short_name",
        "type",
        "industry",
        "scale",
        "tax_no",
        "reg_address",
        "website",
        "source",
        "level",
        "credit_limit",
        "payment_term_days",
        "intro",
        "contact",
        "email",
        "address",
    ):
        if field in payload and payload[field] is not None:
            incoming[field] = payload[field]
    if payload.get("status") is not None:
        new_status = str(payload["status"])
        if new_status == CustomerStatus.BLACKLIST.value:
            raise BusinessRuleError("客户加入黑名单请通过拉黑流程申请审批")
        if new_status != customer.status:
            incoming["status"] = new_status
    if payload.get("owner_user_id") is not None and int(payload["owner_user_id"]) != customer.owner_user_id:
        raise BusinessRuleError("客户负责人变更请通过交接流程")
    if payload.get("dept_id") is not None and int(payload["dept_id"]) != customer.dept_id:
        incoming["dept_id"] = payload["dept_id"]

    approval_changes: dict[str, Any] = {}
    for field in APPROVAL_FIELDS:
        if field in incoming:
            current = getattr(customer, field)
            candidate = incoming[field]
            if field == "tax_no":
                candidate = _normalize_tax_no(candidate)
            if field == "credit_limit":
                candidate = to_decimal(candidate, field_name="信用额度")
            if field == "payment_term_days":
                candidate = int(candidate)
            if str(current if current is not None else "") != str(candidate if candidate is not None else ""):
                approval_changes[field] = candidate
            incoming.pop(field, None)

    _apply_profile_changes(db, customer, incoming, allow_status=True)
    if payload.get("phone") is not None:
        phone = str(payload["phone"] or "").strip()
        customer.phone_enc = encrypt_text(phone) if phone else None
        customer.phone_hash = _phone_hash(phone) if phone else None
        if customer.type == CustomerType.PERSON.value and customer.phone_hash:
            dup = db.execute(
                select(Customer.id).where(
                    Customer.company_id == customer.company_id,
                    Customer.phone_hash == customer.phone_hash,
                    Customer.name == customer.name,
                    Customer.id != customer.id,
                )
            ).first()
            if dup is not None:
                raise ConflictError("该个人客户已存在（姓名+手机号重复）")
    if "tags" in payload and payload["tags"] is not None:
        set_tags(db, customer, list(payload["tags"]))
    customer.version = int(customer.version or 1) + 1
    db.flush()

    instance: WorkflowInstance | None = None
    if approval_changes:
        reason = str(payload.get("change_reason") or "").strip()
        if len(reason) < 2:
            raise BusinessRuleError("关键资料变更需填写变更原因并提交审批")
        instance = _start_change_workflow(db, user, customer, approval_changes, reason)
    write_audit(
        db,
        user=user,
        action="UPDATE_CUSTOMER",
        target_type="CUSTOMER",
        target_id=customer.id,
        before=before,
        after={
            **snapshot(customer),
            "pending_change": approval_changes or None,
            "instance_id": instance.id if instance else None,
        },
    )
    return customer


def pending_change(db: Session, customer_id: int) -> WorkflowInstance | None:
    return (
        db.execute(
            select(WorkflowInstance)
            .where(
                WorkflowInstance.biz_type == "CUSTOMER_CHANGE",
                WorkflowInstance.biz_id == customer_id,
                WorkflowInstance.status == "RUNNING",
            )
            .order_by(WorkflowInstance.id.desc())
        )
        .scalars()
        .first()
    )


def _json_safe(changes: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in changes.items():
        if isinstance(value, Decimal):
            result[key] = str(value)
        elif value is not None:
            result[key] = value
    return result


def _start_change_workflow(
    db: Session, user: User, customer: Customer, changes: dict[str, Any], reason: str
) -> WorkflowInstance:
    pending = pending_change(db, customer.id)
    if pending is not None:
        raise ConflictError("该客户已有进行中的资料变更审批，请等待审批完成")
    safe_changes = _json_safe(changes)
    amount = str(Decimal(str(changes.get("credit_limit") or 0))) if "credit_limit" in changes else "0"
    instance = engine.start_workflow(
        db,
        company_id=customer.company_id,
        dept_id=customer.dept_id or user.dept_id,
        project_id=None,
        initiator=user,
        def_code="CUSTOMER_CHANGE",
        biz_type="CUSTOMER_CHANGE",
        biz_id=customer.id,
        title=f"客户资料变更：{customer.name}",
        context={
            "customer_id": customer.id,
            "customer_name": customer.name,
            "changes": safe_changes,
            "reason": reason,
            "amount": amount,
        },
    )
    write_audit(
        db,
        user=user,
        action="SUBMIT_CUSTOMER_CHANGE",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"changes": safe_changes, "reason": reason, "instance_id": instance.id},
    )
    return instance


def submit_customer_change(
    db: Session, user: User, ctx: ScopeContext, customer_id: int, payload: dict[str, Any]
) -> WorkflowInstance:
    customer = get_customer(db, ctx, customer_id)
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户不能发起资料变更")
    raw_changes = payload.get("changes") or {}
    changes: dict[str, Any] = {}
    for field in ALLOWED_CHANGE_FIELDS:
        if field in raw_changes and raw_changes[field] is not None:
            value = raw_changes[field]
            if field == "status" and str(value) != CustomerStatus.BLACKLIST.value:
                raise BusinessRuleError("状态变更仅支持申请加入黑名单")
            if field == "type" and str(value) not in CUSTOMER_TYPES:
                raise BusinessRuleError("客户类型非法")
            if field == "level" and str(value) not in CUSTOMER_LEVELS:
                raise BusinessRuleError("客户等级非法")
            changes[field] = value
    if not changes:
        raise BusinessRuleError("请提供需要变更的客户资料字段")
    reason = str(payload.get("reason") or "").strip()
    if len(reason) < 2:
        raise BusinessRuleError("请填写变更原因")
    return _start_change_workflow(db, user, customer, changes, reason)


def on_customer_change_approved(db: Session, instance: WorkflowInstance) -> None:
    customer = db.get(Customer, instance.biz_id)
    if customer is None:
        raise BusinessRuleError("客户不存在")
    context = instance.context_json or {}
    raw_changes = context.get("changes") or {}
    changes: dict[str, Any] = {}
    for field in ALLOWED_CHANGE_FIELDS:
        if field in raw_changes and raw_changes[field] is not None:
            changes[field] = raw_changes[field]
    before = snapshot(customer)
    if "credit_limit" in changes:
        changes["credit_limit"] = to_decimal(changes["credit_limit"], field_name="信用额度")
    if "payment_term_days" in changes:
        changes["payment_term_days"] = int(changes["payment_term_days"])
    status_change = changes.pop("status", None)
    _apply_profile_changes(db, customer, changes)
    if status_change == CustomerStatus.BLACKLIST.value:
        customer.status = CustomerStatus.BLACKLIST.value
    customer.version = int(customer.version or 1) + 1
    if "credit_limit" in changes:
        _sync_credit_row(db, customer, instance.initiator_id)
    db.flush()
    write_audit(
        db,
        user=None,
        action="CUSTOMER_CHANGE_APPROVED",
        target_type="CUSTOMER",
        target_id=customer.id,
        company_id=customer.company_id,
        before=before,
        after={**snapshot(customer), "reason": context.get("reason")},
    )
    notify_with_email(
        db,
        company_id=customer.company_id,
        user_ids=[uid for uid in (customer.owner_user_id, instance.initiator_id) if uid],
        title=f"客户资料变更通过：{customer.name}",
        content=f"客户 {customer.code or customer.name} 的资料变更审批已通过并生效。",
        type="APPROVAL",
        biz_type="CUSTOMER_CHANGE",
        biz_id=customer.id,
        link=f"/customers/{customer.id}",
        email=False,
    )


def on_customer_change_rejected(db: Session, instance: WorkflowInstance) -> None:
    customer = db.get(Customer, instance.biz_id)
    if customer is None:
        return
    notify_with_email(
        db,
        company_id=customer.company_id,
        user_ids=[uid for uid in (instance.initiator_id,) if uid],
        title=f"客户资料变更被驳回：{customer.name}",
        content=f"客户 {customer.code or customer.name} 的资料变更审批被驳回，资料保持原值。",
        type="APPROVAL",
        biz_type="CUSTOMER_CHANGE",
        biz_id=customer.id,
        link=f"/customers/{customer.id}",
        email=False,
    )


# ---------------------------------------------------------------- 联系人
def list_contacts(db: Session, ctx: ScopeContext, customer_id: int, limit: int = 200) -> list[CustomerContact]:
    get_customer(db, ctx, customer_id)
    return list(
        db.execute(
            select(CustomerContact)
            .where(CustomerContact.customer_id == customer_id)
            .order_by(CustomerContact.is_primary.desc(), CustomerContact.id)
            .limit(limit)
        )
        .scalars()
        .all()
    )


def add_contact(
    db: Session, user: User, ctx: ScopeContext, customer_id: int, payload: dict[str, Any]
) -> CustomerContact:
    customer = get_customer(db, ctx, customer_id)
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户不能新增联系人")
    name = str(payload.get("name") or "").strip()
    if not name:
        raise BusinessRuleError("联系人姓名不能为空")
    phone = str(payload.get("phone") or "").strip()
    email = str(payload.get("email") or "").strip()
    is_primary = bool(payload.get("is_primary"))
    if is_primary:
        _clear_primary_contact(db, customer.id)
    item = CustomerContact(
        company_id=customer.company_id,
        customer_id=customer.id,
        name=name[:64],
        title=(payload.get("title") or "")[:64] or None,
        phone_enc=encrypt_text(phone) if phone else None,
        email_enc=encrypt_text(email) if email else None,
        wechat=(payload.get("wechat") or "")[:64] or None,
        is_primary=is_primary,
        status=str(payload.get("status") or "ACTIVE")[:16],
        remark=(payload.get("remark") or "")[:500] or None,
    )
    db.add(item)
    db.flush()
    write_audit(
        db,
        user=user,
        action="ADD_CUSTOMER_CONTACT",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"contact_id": item.id, "name": item.name, "is_primary": item.is_primary},
    )
    return item


def _get_contact(db: Session, ctx: ScopeContext, contact_id: int) -> tuple[CustomerContact, Customer]:
    item = db.get(CustomerContact, contact_id)
    if item is None or item.company_id != ctx.company_id:
        raise NotFoundError("联系人不存在")
    customer = get_customer(db, ctx, item.customer_id)
    return item, customer


def _clear_primary_contact(db: Session, customer_id: int) -> None:
    rows = db.execute(
        select(CustomerContact).where(CustomerContact.customer_id == customer_id, CustomerContact.is_primary.is_(True))
    ).scalars()
    for row in rows:
        row.is_primary = False
    db.flush()


def update_contact(
    db: Session, user: User, ctx: ScopeContext, contact_id: int, payload: dict[str, Any]
) -> CustomerContact:
    item, customer = _get_contact(db, ctx, contact_id)
    before = snapshot(item)
    if payload.get("name") is not None and str(payload["name"]).strip():
        item.name = str(payload["name"]).strip()[:64]
    if payload.get("title") is not None:
        item.title = str(payload["title"])[:64] or None
    if payload.get("phone") is not None:
        phone = str(payload["phone"] or "").strip()
        item.phone_enc = encrypt_text(phone) if phone else None
    if payload.get("email") is not None:
        email = str(payload["email"] or "").strip()
        item.email_enc = encrypt_text(email) if email else None
    if payload.get("wechat") is not None:
        item.wechat = str(payload["wechat"])[:64] or None
    if payload.get("remark") is not None:
        item.remark = str(payload["remark"])[:500] or None
    if payload.get("status") is not None:
        item.status = str(payload["status"])[:16]
    if payload.get("is_primary") is not None:
        is_primary = bool(payload["is_primary"])
        if is_primary:
            _clear_primary_contact(db, item.customer_id)
        item.is_primary = is_primary
    db.flush()
    write_audit(
        db,
        user=user,
        action="UPDATE_CUSTOMER_CONTACT",
        target_type="CUSTOMER",
        target_id=customer.id,
        before=before,
        after=snapshot(item),
    )
    return item


def delete_contact(db: Session, user: User, ctx: ScopeContext, contact_id: int) -> CustomerContact:
    item, customer = _get_contact(db, ctx, contact_id)
    item.status = "INACTIVE"
    item.is_primary = False
    db.flush()
    write_audit(
        db,
        user=user,
        action="DELETE_CUSTOMER_CONTACT",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"contact_id": item.id, "status": "INACTIVE"},
    )
    return item


def view_plain_contacts(db: Session, user: User, ctx: ScopeContext, customer_id: int) -> list[dict[str, Any]]:
    """查看联系人明文（需 customer:contact:view_plain 权限），查看行为写审计。"""
    customer = get_customer(db, ctx, customer_id)
    rows = list_contacts(db, ctx, customer_id, limit=500)
    result: list[dict[str, Any]] = []
    for row in rows:
        result.append(
            {
                "id": row.id,
                "customer_id": row.customer_id,
                "name": row.name,
                "title": row.title,
                "phone": decrypt_text(row.phone_enc) if row.phone_enc else "",
                "email": decrypt_text(row.email_enc) if row.email_enc else "",
                "wechat": row.wechat,
                "is_primary": row.is_primary,
                "status": row.status,
                "remark": row.remark,
                "created_at": row.created_at.isoformat(sep=" ") if row.created_at else None,
                "updated_at": row.updated_at.isoformat(sep=" ") if row.updated_at else None,
            }
        )
    write_audit(
        db,
        user=user,
        action="VIEW_CUSTOMER_CONTACT_PLAIN",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"contact_ids": [row.id for row in rows]},
    )
    return result


# ---------------------------------------------------------------- 跟进
def list_follows(db: Session, ctx: ScopeContext, customer_id: int, limit: int = 200) -> list[CustomerFollow]:
    get_customer(db, ctx, customer_id)
    return list(
        db.execute(
            select(CustomerFollow)
            .where(CustomerFollow.customer_id == customer_id)
            .order_by(CustomerFollow.follow_at.desc(), CustomerFollow.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def add_follow(
    db: Session, user: User, ctx: ScopeContext, customer_id: int, payload: dict[str, Any]
) -> CustomerFollow:
    customer = get_customer(db, ctx, customer_id)
    content = str(payload.get("content") or "").strip()
    if not content:
        raise BusinessRuleError("跟进内容不能为空")
    way = str(payload.get("way") or "VISIT").upper()
    if way not in FOLLOW_WAYS:
        raise BusinessRuleError("跟进方式非法")
    contact_id = payload.get("contact_id")
    if contact_id:
        contact = db.get(CustomerContact, int(contact_id))
        if contact is None or contact.customer_id != customer.id:
            raise BusinessRuleError("联系人不存在")
    follow_at = payload.get("follow_at") or now()
    if isinstance(follow_at, str):
        follow_at = datetime.fromisoformat(follow_at)
    attachments = ensure_files(db, list(payload.get("attachments") or []), customer.company_id)
    item = CustomerFollow(
        company_id=customer.company_id,
        customer_id=customer.id,
        contact_id=int(contact_id) if contact_id else None,
        way=way,
        content=content[:2000],
        follow_at=follow_at,
        next_follow_at=payload.get("next_follow_at"),
        owner_user_id=user.id,
        attachments=attachments,
    )
    db.add(item)
    if customer.last_follow_at is None or customer.last_follow_at < follow_at:
        customer.last_follow_at = follow_at
    if customer.status == CustomerStatus.DORMANT.value:
        customer.status = CustomerStatus.ACTIVE.value
    db.flush()
    write_audit(
        db,
        user=user,
        action="ADD_CUSTOMER_FOLLOW",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"follow_id": item.id, "way": way, "follow_at": str(follow_at)},
    )
    return item


def follow_stats(
    db: Session,
    ctx: ScopeContext,
    *,
    owner_user_id: int | None = None,
    customer_id: int | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> dict[str, Any]:
    stmt = select(CustomerFollow).where(CustomerFollow.company_id == ctx.company_id)
    if owner_user_id:
        stmt = stmt.where(CustomerFollow.owner_user_id == owner_user_id)
    if customer_id:
        stmt = stmt.where(CustomerFollow.customer_id == customer_id)
    if date_from:
        stmt = stmt.where(CustomerFollow.follow_at >= date_from)
    if date_to:
        stmt = stmt.where(CustomerFollow.follow_at <= date_to)
    rows = list(db.execute(stmt).scalars().all())
    by_way: dict[str, int] = {}
    due_next = 0
    now_value = now()
    for row in rows:
        by_way[row.way] = by_way.get(row.way, 0) + 1
        if row.next_follow_at and row.next_follow_at <= now_value:
            due_next += 1
    return {"total": len(rows), "by_way": by_way, "overdue_next_follow": due_next}


# ---------------------------------------------------------------- 信用
def credit_view(db: Session, customer: Customer) -> dict[str, Any]:
    stats = receivable_service.customer_stats(db, customer.id)
    credit_limit = Decimal(str(customer.credit_limit or 0))
    balance = Decimal(str(stats["balance"] or 0))
    overdue_amount = Decimal(str(stats["overdue_amount"] or 0))
    overdue_days = int(stats["overdue_days"] or 0)
    available = credit_limit - balance
    if overdue_amount > 0:
        risk = "HIGH" if overdue_days > 30 else "MEDIUM"
    elif credit_limit > 0 and balance > credit_limit:
        risk = "MEDIUM"
    else:
        risk = "LOW"
    row = db.execute(select(CustomerCredit).where(CustomerCredit.customer_id == customer.id)).scalar_one_or_none()
    if row is not None:
        row.credit_limit = credit_limit
        row.used_amount = balance
        row.overdue_amount = overdue_amount
        row.overdue_days = overdue_days
        row.risk_level = risk
    return {
        "credit_limit": float(credit_limit),
        "receivable_balance": float(balance),
        "available": float(available),
        "over_limit": bool(credit_limit > 0 and balance > credit_limit),
        "overdue_amount": float(overdue_amount),
        "overdue_days": overdue_days,
        "risk_level": risk,
    }


# ---------------------------------------------------------------- 交接与公海
def start_handover(
    db: Session, user: User, ctx: ScopeContext, customer_id: int, payload: dict[str, Any]
) -> CustomerHandover:
    customer = get_customer(db, ctx, customer_id)
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户不能交接")
    to_user = _check_user(db, payload.get("to_user_id"), customer.company_id, "接收人")
    if to_user is None:
        raise BusinessRuleError("请选择交接接收人")
    if customer.owner_user_id == to_user.id:
        raise BusinessRuleError("接收人与当前负责人相同")
    reason = str(payload.get("reason") or "").strip()[:500] or None
    from_user = db.get(User, customer.owner_user_id) if customer.owner_user_id else None
    item = CustomerHandover(
        company_id=customer.company_id,
        customer_id=customer.id,
        from_user_id=customer.owner_user_id,
        to_user_id=to_user.id,
        reason=reason,
        handover_json=payload.get("handover") or {},
        status="PENDING",
        creator_id=user.id,
    )
    db.add(item)
    db.flush()
    instance = engine.start_workflow(
        db,
        company_id=customer.company_id,
        dept_id=customer.dept_id or user.dept_id,
        project_id=None,
        initiator=user,
        def_code="HANDOVER",
        biz_type="HANDOVER",
        biz_id=item.id,
        title=f"客户交接：{customer.name} -> {to_user.real_name}",
        context={
            "customer_id": customer.id,
            "customer_name": customer.name,
            "from_user_id": customer.owner_user_id,
            "to_user_id": to_user.id,
            "from_user_name": from_user.real_name if from_user else "",
            "to_user_name": to_user.real_name,
            "reason": reason or "",
            "amount": "0",
        },
    )
    item.instance_id = instance.id
    db.flush()
    write_audit(
        db,
        user=user,
        action="SUBMIT_CUSTOMER_HANDOVER",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"handover_id": item.id, "to_user_id": to_user.id, "instance_id": instance.id},
    )
    return item


def list_handovers(db: Session, ctx: ScopeContext, customer_id: int, limit: int = 50) -> list[CustomerHandover]:
    get_customer(db, ctx, customer_id)
    return list(
        db.execute(
            select(CustomerHandover)
            .where(CustomerHandover.customer_id == customer_id)
            .order_by(CustomerHandover.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def on_handover_approved(db: Session, instance: WorkflowInstance) -> None:
    handover = db.get(CustomerHandover, instance.biz_id)
    if handover is None:
        raise BusinessRuleError("客户交接单不存在")
    customer = db.get(Customer, handover.customer_id)
    if customer is None:
        raise BusinessRuleError("客户不存在")
    before = {"owner_user_id": customer.owner_user_id, "dept_id": customer.dept_id}
    to_user = db.get(User, handover.to_user_id)
    customer.owner_user_id = handover.to_user_id
    if to_user is not None and to_user.dept_id:
        customer.dept_id = to_user.dept_id
    customer.version = int(customer.version or 1) + 1
    handover.status = "APPROVED"
    db.flush()
    write_audit(
        db,
        user=None,
        action="CUSTOMER_HANDOVER_APPROVED",
        target_type="CUSTOMER",
        target_id=customer.id,
        company_id=customer.company_id,
        before=before,
        after={"owner_user_id": customer.owner_user_id, "dept_id": customer.dept_id},
    )
    notify_with_email(
        db,
        company_id=customer.company_id,
        user_ids=[uid for uid in (customer.owner_user_id, handover.from_user_id, instance.initiator_id) if uid],
        title=f"客户交接完成：{customer.name}",
        content=f"客户 {customer.code or customer.name} 的负责人已完成交接。",
        type="APPROVAL",
        biz_type="HANDOVER",
        biz_id=handover.id,
        link=f"/customers/{customer.id}",
        email=False,
    )


def on_handover_rejected(db: Session, instance: WorkflowInstance) -> None:
    handover = db.get(CustomerHandover, instance.biz_id)
    if handover is None:
        return
    handover.status = "REJECTED"
    db.flush()
    notify_with_email(
        db,
        company_id=handover.company_id,
        user_ids=[uid for uid in (instance.initiator_id,) if uid],
        title="客户交接被驳回",
        content=f"客户交接申请（ID {handover.id}）未通过审批。",
        type="APPROVAL",
        biz_type="HANDOVER",
        biz_id=handover.id,
        link=f"/customers/{handover.customer_id}",
        email=False,
    )


def claim_customer(db: Session, user: User, ctx: ScopeContext, customer_id: int) -> Customer:
    """公海认领：无负责人客户（或强制释放）由当前用户认领，写审计。"""
    customer = db.get(Customer, customer_id)
    if customer is None or customer.company_id != ctx.company_id:
        raise NotFoundError("客户不存在")
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户不能被认领")
    if customer.owner_user_id:
        raise BusinessRuleError("客户已有负责人，请通过交接流程变更")
    customer.owner_user_id = user.id
    customer.dept_id = user.dept_id or customer.dept_id
    if customer.status == CustomerStatus.DORMANT.value:
        customer.status = CustomerStatus.ACTIVE.value
    customer.version = int(customer.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=user,
        action="CLAIM_CUSTOMER",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"owner_user_id": user.id},
    )
    return customer


def release_customer(db: Session, user: User, ctx: ScopeContext, customer_id: int) -> Customer:
    """释放到公海（负责人置空，仅限无在途合同/项目的客户）。"""
    customer = get_customer(db, ctx, customer_id)
    _assert_no_active_contract_or_project(db, customer)
    before = {"owner_user_id": customer.owner_user_id}
    customer.owner_user_id = None
    customer.version = int(customer.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=user,
        action="RELEASE_CUSTOMER",
        target_type="CUSTOMER",
        target_id=customer.id,
        before=before,
        after={"owner_user_id": None},
    )
    return customer


def _assert_no_active_contract_or_project(db: Session, customer: Customer) -> None:
    contract_count = int(
        db.execute(
            select(func.count(Contract.id)).where(
                Contract.customer_id == customer.id,
                Contract.status.notin_(["TERMINATED", "CANCELED", "ARCHIVED"]),
            )
        ).scalar_one()
    )
    if contract_count:
        raise BusinessRuleError("客户存在有效合同，禁止停用或释放")
    project_count = int(
        db.execute(
            select(func.count(Project.id)).where(
                Project.customer_id == customer.id,
                Project.status.notin_(["CLOSED", "ARCHIVED", "CANCELED"]),
            )
        ).scalar_one()
    )
    if project_count:
        raise BusinessRuleError("客户存在进行中的项目，禁止停用或释放")


def deactivate_customer(db: Session, user: User, ctx: ScopeContext, customer_id: int) -> Customer:
    customer = get_customer(db, ctx, customer_id)
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户请使用解除黑名单操作")
    _assert_no_active_contract_or_project(db, customer)
    before = {"status": customer.status}
    customer.status = CustomerStatus.DORMANT.value
    customer.version = int(customer.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=user,
        action="DEACTIVATE_CUSTOMER",
        target_type="CUSTOMER",
        target_id=customer.id,
        before=before,
        after={"status": customer.status},
    )
    return customer


# ---------------------------------------------------------------- 黑名单
def blacklist_customer(
    db: Session, user: User, ctx: ScopeContext, customer_id: int, reason: str
) -> WorkflowInstance:
    """客户拉黑需审批：走 CUSTOMER_CHANGE 流程，将 status 变更为 BLACKLIST。"""
    if not reason or len(reason.strip()) < 3:
        raise BusinessRuleError("请填写加入黑名单的原因")
    customer = get_customer(db, ctx, customer_id)
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("客户已在黑名单中")
    return _start_change_workflow(db, user, customer, {"status": CustomerStatus.BLACKLIST.value}, reason.strip()[:500])


def restore_customer(db: Session, user: User, ctx: ScopeContext, customer_id: int) -> Customer:
    customer = get_customer(db, ctx, customer_id)
    if customer.status != CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("客户不在黑名单中")
    customer.status = CustomerStatus.ACTIVE.value
    customer.version = int(customer.version or 1) + 1
    db.flush()
    write_audit(db, user=user, action="RESTORE_CUSTOMER", target_type="CUSTOMER", target_id=customer.id)
    return customer


# ---------------------------------------------------------------- 投诉与满意度
def list_complaints(db: Session, ctx: ScopeContext, customer_id: int, limit: int = 100) -> list[CustomerComplaint]:
    get_customer(db, ctx, customer_id)
    return list(
        db.execute(
            select(CustomerComplaint)
            .where(CustomerComplaint.customer_id == customer_id)
            .order_by(CustomerComplaint.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def create_complaint(
    db: Session, user: User, ctx: ScopeContext, customer_id: int, payload: dict[str, Any]
) -> CustomerComplaint:
    customer = get_customer(db, ctx, customer_id)
    title = str(payload.get("title") or "").strip()
    if not title:
        raise BusinessRuleError("投诉标题不能为空")
    owner = _check_user(db, payload.get("owner_user_id") or user.id, customer.company_id, "处理人")
    item = CustomerComplaint(
        company_id=customer.company_id,
        customer_id=customer.id,
        title=title[:255],
        level=str(payload.get("level") or "NORMAL")[:16],
        content=(payload.get("content") or "")[:2000],
        owner_user_id=owner.id if owner else user.id,
        due_date=to_date(payload.get("due_date")),
        status="OPEN",
        creator_id=user.id,
    )
    db.add(item)
    db.flush()
    write_audit(
        db,
        user=user,
        action="CREATE_CUSTOMER_COMPLAINT",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"complaint_id": item.id, "title": item.title},
    )
    return item


def close_complaint(
    db: Session, user: User, ctx: ScopeContext, complaint_id: int, solution: str
) -> CustomerComplaint:
    item = db.get(CustomerComplaint, complaint_id)
    if item is None or item.company_id != ctx.company_id:
        raise NotFoundError("投诉记录不存在")
    get_customer(db, ctx, item.customer_id)
    if item.status == "CLOSED":
        return item
    if not solution or len(solution.strip()) < 2:
        raise BusinessRuleError("请填写投诉处理方案")
    item.solution = solution.strip()[:2000]
    item.status = "CLOSED"
    item.closed_at = now()
    db.flush()
    write_audit(
        db,
        user=user,
        action="CLOSE_CUSTOMER_COMPLAINT",
        target_type="CUSTOMER",
        target_id=item.customer_id,
        after={"complaint_id": item.id},
    )
    return item


def list_satisfaction(db: Session, ctx: ScopeContext, customer_id: int, limit: int = 100) -> list[CustomerSatisfaction]:
    get_customer(db, ctx, customer_id)
    return list(
        db.execute(
            select(CustomerSatisfaction)
            .where(CustomerSatisfaction.customer_id == customer_id)
            .order_by(CustomerSatisfaction.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )


def create_satisfaction(
    db: Session, user: User, ctx: ScopeContext, customer_id: int, payload: dict[str, Any]
) -> CustomerSatisfaction:
    customer = get_customer(db, ctx, customer_id)
    score = int(payload.get("score") or 0)
    if score < 1 or score > 5:
        raise BusinessRuleError("满意度评分需在 1-5 之间")
    project_id = payload.get("project_id")
    if project_id:
        project = db.get(Project, int(project_id))
        if project is None or project.company_id != customer.company_id:
            raise BusinessRuleError("项目不存在")
    item = CustomerSatisfaction(
        company_id=customer.company_id,
        customer_id=customer.id,
        project_id=int(project_id) if project_id else None,
        evaluator=(payload.get("evaluator") or "")[:128] or None,
        score=score,
        comment=(payload.get("comment") or "")[:1000] or None,
        eval_date=to_date(payload.get("eval_date")) or today(),
        creator_id=user.id,
    )
    db.add(item)
    db.flush()
    write_audit(
        db,
        user=user,
        action="CREATE_CUSTOMER_SATISFACTION",
        target_type="CUSTOMER",
        target_id=customer.id,
        after={"satisfaction_id": item.id, "score": score},
    )
    return item


# ---------------------------------------------------------------- 360° 视图
def customer_contracts(db: Session, customer: Customer, limit: int = 50) -> list[Contract]:
    party_ids = list(
        db.execute(
            select(ContractParty.contract_id).where(
                ContractParty.party_type == "CUSTOMER", ContractParty.party_id == customer.id
            )
        ).scalars()
    )
    ids = set(party_ids)
    stmt = select(Contract).where(Contract.company_id == customer.company_id)
    if ids:
        stmt = stmt.where(or_(Contract.customer_id == customer.id, Contract.id.in_(ids)))
    else:
        stmt = stmt.where(Contract.customer_id == customer.id)
    return list(db.execute(stmt.order_by(Contract.id.desc()).limit(limit)).scalars().all())


def build_overview(db: Session, ctx: ScopeContext, customer_id: int) -> dict[str, Any]:
    customer = get_customer(db, ctx, customer_id)
    contacts = list_contacts(db, ctx, customer.id)
    follows = list_follows(db, ctx, customer.id, limit=10)
    credit = credit_view(db, customer)
    contracts = customer_contracts(db, customer)
    project_ids = {item.main_project_id for item in contracts if item.main_project_id} | {
        item.project_id for item in contracts if item.project_id
    }
    projects = list(
        db.execute(
            select(Project)
            .where(
                Project.company_id == customer.company_id,
                or_(Project.customer_id == customer.id, Project.id.in_(project_ids or {0})),
            )
            .order_by(Project.id.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    revenue_total = Decimal(
        str(
            db.execute(
                select(func.coalesce(func.sum(RevenueConfirm.amount), 0)).where(
                    RevenueConfirm.customer_id == customer.id,
                    RevenueConfirm.status == "CONFIRMED",
                )
            ).scalar_one()
        )
    )
    receipt_total = Decimal(
        str(
            db.execute(
                select(func.coalesce(func.sum(Receipt.amount), 0)).where(
                    Receipt.customer_id == customer.id,
                    Receipt.status == "REGISTERED",
                )
            ).scalar_one()
        )
    )
    receivables = list(
        db.execute(
            select(Receivable)
            .where(Receivable.customer_id == customer.id)
            .order_by(Receivable.id.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )
    complaints = list_complaints(db, ctx, customer.id, limit=20)
    satisfactions = list_satisfaction(db, ctx, customer.id, limit=20)
    scores = [int(item.score) for item in satisfactions if item.score]
    sale_amount = sum(
        (Decimal(str(item.amount or 0)) for item in contracts if item.category == "SALE"), Decimal("0")
    )
    stats = follow_stats(db, ctx, customer_id=customer.id)
    return {
        "customer": customer,
        "contacts": contacts,
        "tags": customer_tags(db, customer.id),
        "follows": follows,
        "follow_stats": stats,
        "credit": credit,
        "contracts": contracts,
        "projects": projects,
        "revenue_total": revenue_total,
        "receipt_total": receipt_total,
        "receivables": receivables,
        "complaints": complaints,
        "open_complaints": sum(1 for item in complaints if item.status != "CLOSED"),
        "satisfactions": satisfactions,
        "satisfaction_avg": round(sum(scores) / len(scores), 2) if scores else 0,
        "contract_amount_total": sale_amount,
    }


def export_customers(
    db: Session,
    user: User,
    ctx: ScopeContext,
    *,
    status: str | None = None,
    level: str | None = None,
    tag: str | None = None,
    keyword: str | None = None,
) -> list[Customer]:
    stmt = _base_query(ctx)
    if status:
        stmt = stmt.where(Customer.status == status)
    if level:
        stmt = stmt.where(Customer.level == level)
    if tag:
        tag_name = str(tag).strip()
        tag_ids = select(CustomerTag.id).where(
            CustomerTag.company_id == ctx.company_id, CustomerTag.name == tag_name
        )
        if tag_name.isdigit():
            tag_ids = select(CustomerTag.id).where(
                CustomerTag.company_id == ctx.company_id,
                or_(CustomerTag.name == tag_name, CustomerTag.id == int(tag_name)),
            )
        stmt = stmt.where(
            Customer.id.in_(
                select(CustomerTagRel.customer_id).where(CustomerTagRel.tag_id.in_(tag_ids))
            )
        )
    if keyword:
        stmt = stmt.where(
            or_(
                Customer.name.like(f"%{keyword}%"),
                Customer.code.like(f"%{keyword}%"),
                Customer.short_name.like(f"%{keyword}%"),
            )
        )
    stmt = stmt.order_by(Customer.id.desc())
    rows = list(db.execute(stmt).scalars().all())
    write_audit(
        db,
        user=user,
        action="EXPORT_CUSTOMER",
        target_type="CUSTOMER",
        target_id=0,
        after={
            "count": len(rows),
            "filters": {"status": status, "level": level, "tag": tag, "keyword": keyword},
        },
    )
    return rows


# ---------------------------------------------------------------- 定时任务：休眠与公海
def scan_dormant_customers(
    db: Session, company_id: int | None = None, *, days: int = DORMANT_DAYS, now_value: datetime | None = None
) -> dict[str, Any]:
    """超过 N 天无跟进的活跃客户置为 DORMANT 并释放到公海，通知原负责人。"""
    now_value = now_value or now()
    cutoff = now_value - timedelta(days=days)
    stmt = select(Customer).where(Customer.status == CustomerStatus.ACTIVE.value)
    if company_id:
        stmt = stmt.where(Customer.company_id == company_id)
    rows = list(db.execute(stmt).scalars().all())
    moved: list[int] = []
    for customer in rows:
        last = customer.last_follow_at or customer.created_at
        if last is not None and last > cutoff:
            continue
        before = {"status": customer.status, "owner_user_id": customer.owner_user_id}
        owner_user_id = customer.owner_user_id
        customer.status = CustomerStatus.DORMANT.value
        customer.owner_user_id = None
        moved.append(customer.id)
        write_audit(
            db,
            user=None,
            action="CUSTOMER_AUTO_DORMANT",
            target_type="CUSTOMER",
            target_id=customer.id,
            company_id=customer.company_id,
            before=before,
            after={"status": customer.status, "owner_user_id": None, "days": days},
        )
        if owner_user_id:
            notify_with_email(
                db,
                company_id=customer.company_id,
                user_ids=[owner_user_id],
                title=f"客户休眠提醒：{customer.name}",
                content=f"客户 {customer.name} 超过 {days} 天无跟进，已自动置为休眠并释放到公海。",
                type="ALERT",
                biz_type="CUSTOMER",
                biz_id=customer.id,
                link=f"/customers/{customer.id}",
                email=False,
            )
    if moved:
        db.flush()
    return {"company_id": company_id, "count": len(moved), "customer_ids": moved}
