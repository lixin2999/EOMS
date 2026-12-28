"""应付账款：采购合同付款计划生成应付，付款执行后核销（支持指定应付单与 FIFO 自动核销）。"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, NotFoundError
from app.core.pagination import PageParams
from app.core.scope import ScopeContext, scope_condition
from app.models.contract import ContractPaymentPlan
from app.models.enums import PayableStatus, PayDirection, PlanStatus
from app.models.finance import Payable, Payment, Settlement
from app.models.iam import User
from app.models.vendor import Contract, Vendor
from app.services.common import company_code
from app.services.cost.ledger import ensure_period_open
from app.utils.datetime import now, to_date, today
from app.utils.money import to_decimal
from app.utils.numbering import next_no

ACTIVE_STATUSES = {
    PayableStatus.OPEN.value,
    PayableStatus.PARTIAL.value,
    PayableStatus.OVERDUE.value,
}


def _base_query(ctx: ScopeContext) -> Select:
    stmt = select(Payable)
    condition = scope_condition(ctx, Payable)
    return stmt.where(condition) if condition is not None else stmt


def refresh_status(item: Payable, on_date: date | None = None) -> None:
    if item.status == PayableStatus.CANCELED.value:
        return
    amount = Decimal(str(item.amount or 0))
    paid = Decimal(str(item.paid_amount or 0))
    on_date = on_date or today()
    if paid >= amount:
        item.status = PayableStatus.SETTLED.value
        return
    if item.due_date and item.due_date < on_date:
        item.status = PayableStatus.OVERDUE.value
    elif paid > 0:
        item.status = PayableStatus.PARTIAL.value
    else:
        item.status = PayableStatus.OPEN.value


def list_payables(
    db: Session,
    ctx: ScopeContext,
    params: PageParams,
    *,
    vendor_id: int | None = None,
    contract_id: int | None = None,
    project_id: int | None = None,
    status: str | None = None,
) -> dict:
    stmt = _base_query(ctx)
    if vendor_id:
        stmt = stmt.where(Payable.vendor_id == vendor_id)
    if contract_id:
        stmt = stmt.where(Payable.contract_id == contract_id)
    if project_id:
        stmt = stmt.where(Payable.project_id == project_id)
    if status:
        stmt = stmt.where(Payable.status == status)
    stmt = stmt.order_by(Payable.id.desc())
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one())
    items = list(db.execute(stmt.limit(params.page_size).offset(params.offset)).scalars().all())
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


def get_payable(db: Session, ctx: ScopeContext, payable_id: int) -> Payable:
    item = db.execute(_base_query(ctx).where(Payable.id == payable_id)).scalar_one_or_none()
    if item is None:
        raise NotFoundError("应付单不存在或无权访问")
    return item


def create_payable(db: Session, user: User, ctx: ScopeContext, payload: dict[str, Any]) -> Payable:
    vendor = db.get(Vendor, int(payload.get("vendor_id") or 0))
    if vendor is None or vendor.company_id != user.company_id:
        raise BusinessRuleError("供应商不存在")
    contract_id = payload.get("contract_id")
    if contract_id:
        contract = db.get(Contract, int(contract_id))
        if contract is None or contract.company_id != user.company_id:
            raise BusinessRuleError("合同不存在")
        if contract.vendor_id and contract.vendor_id != vendor.id:
            raise BusinessRuleError("合同与供应商不匹配")
    amount = to_decimal(payload.get("amount"), field_name="应付金额")
    if amount <= 0:
        raise BusinessRuleError("应付金额必须大于 0")
    item = Payable(
        company_id=user.company_id,
        dept_id=user.dept_id,
        project_id=payload.get("project_id"),
        creator_id=user.id,
        no=next_no(db, "AP", company_code=company_code(db, user.company_id), period=now().strftime("%Y%m")),
        vendor_id=vendor.id,
        contract_id=int(contract_id) if contract_id else None,
        source_type="MANUAL",
        source_id=None,
        amount=amount,
        paid_amount=Decimal("0.00"),
        due_date=to_date(payload.get("due_date")),
        currency=str(payload.get("currency") or "CNY")[:8],
        remark=(payload.get("remark") or "")[:1000],
        status=PayableStatus.OPEN.value,
    )
    refresh_status(item)
    db.add(item)
    db.flush()
    from app.services.iam.audit import snapshot, write_audit

    write_audit(
        db,
        user=user,
        action="CREATE_PAYABLE",
        target_type="PAYABLE",
        target_id=item.id,
        after=snapshot(item),
    )
    return item


def create_from_contract(db: Session, contract: Contract) -> list[Payable]:
    """采购合同生效后按付款计划（或合同整体）生成应付，按 source_type/source_id 幂等。"""
    if not contract.vendor_id:
        return []
    created: list[Payable] = []
    base = {
        "company_id": contract.company_id,
        "dept_id": contract.dept_id,
        "project_id": contract.main_project_id or contract.project_id,
        "creator_id": contract.owner_user_id or contract.creator_id,
        "vendor_id": contract.vendor_id,
        "contract_id": contract.id,
        "currency": contract.currency or "CNY",
    }
    plans = list(
        db.execute(
            select(ContractPaymentPlan)
            .where(
                ContractPaymentPlan.contract_id == contract.id,
                ContractPaymentPlan.direction == PayDirection.PAY.value,
            )
            .order_by(ContractPaymentPlan.seq, ContractPaymentPlan.id)
        )
        .scalars()
        .all()
    )
    if plans:
        for plan in plans:
            if Decimal(str(plan.amount or 0)) <= 0:
                continue
            exists = db.execute(
                select(Payable.id).where(
                    Payable.source_type == "PAYMENT_PLAN", Payable.source_id == plan.id
                )
            ).first()
            if exists is not None:
                continue
            item = Payable(
                **base,
                no=next_no(
                    db, "AP", company_code=company_code(db, contract.company_id), period=now().strftime("%Y%m")
                ),
                source_type="PAYMENT_PLAN",
                source_id=plan.id,
                amount=Decimal(str(plan.amount)),
                paid_amount=Decimal(str(plan.settled_amount or 0)),
                due_date=plan.plan_date,
                remark=f"合同付款计划生成：{contract.no} / {plan.name}"[:1000],
                status=PayableStatus.OPEN.value,
            )
            refresh_status(item)
            db.add(item)
            created.append(item)
        if created:
            db.flush()
        return created

    if Decimal(str(contract.amount or 0)) <= 0:
        return []
    exists = db.execute(
        select(Payable.id).where(Payable.source_type == "CONTRACT", Payable.source_id == contract.id)
    ).first()
    if exists is not None:
        return []
    item = Payable(
        **base,
        no=next_no(db, "AP", company_code=company_code(db, contract.company_id), period=now().strftime("%Y%m")),
        source_type="CONTRACT",
        source_id=contract.id,
        amount=Decimal(str(contract.amount)),
        paid_amount=Decimal("0.00"),
        due_date=contract.expiry_date or contract.end_date,
        remark=f"采购合同应付：{contract.no}"[:1000],
        status=PayableStatus.OPEN.value,
    )
    refresh_status(item)
    db.add(item)
    db.flush()
    return [item]


def _sync_payment_plan(db: Session, payable: Payable, applied: Decimal, pay_date: date) -> None:
    if payable.source_type != "PAYMENT_PLAN" or not payable.source_id:
        return
    plan = db.get(ContractPaymentPlan, int(payable.source_id))
    if plan is None:
        return
    plan.settled_amount = Decimal(str(plan.settled_amount or 0)) + applied
    plan.actual_date = pay_date
    if plan.settled_amount >= Decimal(str(plan.amount or 0)):
        plan.status = PlanStatus.PAID.value
    elif plan.settled_amount > 0:
        plan.status = PlanStatus.PARTIAL.value
    else:
        plan.status = PlanStatus.UNPAID.value


def apply_payment(db: Session, payment: Payment, user: User | None, *, payable_id: int | None = None) -> Decimal:
    """付款执行后核销应付：支持指定应付单（不得超未付余额）或按合同/供应商 FIFO 自动核销。"""
    if payment.status != "PAID":
        return Decimal("0.00")
    existing = db.execute(
        select(Settlement.id).where(
            Settlement.biz_type == "PAYMENT", Settlement.source_id == payment.id
        )
    ).first()
    if existing is not None:
        return Decimal("0.00")
    pay_date = payment.pay_date or today()
    ensure_period_open(db, payment.company_id, pay_date)

    cash = Decimal(str(payment.amount or 0))
    if cash <= 0:
        return Decimal("0.00")
    explicit_id = payable_id or payment.payable_id

    if explicit_id:
        target = db.get(Payable, int(explicit_id))
        if target is None or target.company_id != payment.company_id:
            raise BusinessRuleError("应付单不存在")
        if target.status == PayableStatus.CANCELED.value:
            raise BusinessRuleError("应付单已取消，不能核销")
        if payment.vendor_id and target.vendor_id and payment.vendor_id != target.vendor_id:
            raise BusinessRuleError("付款供应商与应付供应商不一致")
        if payment.contract_id and target.contract_id and payment.contract_id != target.contract_id:
            raise BusinessRuleError("付款合同与应付合同不一致")
        remaining = Decimal(str(target.amount or 0)) - Decimal(str(target.paid_amount or 0))
        if cash > remaining:
            raise BusinessRuleError("付款金额超过应付未付余额，超付需先审批或调整付款金额")
        candidates = [target]
    else:
        stmt = select(Payable).where(
            Payable.company_id == payment.company_id,
            Payable.status.in_(list(ACTIVE_STATUSES)),
        )
        if payment.contract_id:
            stmt = stmt.where(Payable.contract_id == payment.contract_id)
        elif payment.vendor_id:
            stmt = stmt.where(Payable.vendor_id == payment.vendor_id)
        else:
            return Decimal("0.00")
        candidates = list(
            db.execute(
                stmt.order_by(Payable.due_date.is_(None), Payable.due_date, Payable.id)
            )
            .scalars()
            .all()
        )

    applied_total = Decimal("0.00")
    for target in candidates:
        if cash <= 0:
            break
        if target.status not in ACTIVE_STATUSES:
            continue
        remaining = Decimal(str(target.amount or 0)) - Decimal(str(target.paid_amount or 0))
        if remaining <= 0:
            continue
        applied = min(cash, remaining)
        target.paid_amount = Decimal(str(target.paid_amount or 0)) + applied
        refresh_status(target)
        _sync_payment_plan(db, target, applied, pay_date)
        db.add(
            Settlement(
                company_id=payment.company_id,
                biz_type="PAYMENT",
                source_id=payment.id,
                target_id=target.id,
                amount=applied,
                settle_date=pay_date,
                operator_id=user.id if user else payment.applicant_id,
                remark=f"付款核销：{payment.no}"[:255],
            )
        )
        applied_total += applied
        cash -= applied

    if applied_total > 0 and payment.payable_id is None and explicit_id:
        payment.payable_id = int(explicit_id)
    db.flush()
    return applied_total


def reverse_payment(db: Session, payment: Payment) -> int:
    """冲回付款已核销金额，恢复应付余额。"""
    rows = list(
        db.execute(
            select(Settlement).where(
                Settlement.biz_type == "PAYMENT", Settlement.source_id == payment.id
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for row in rows:
        target = db.get(Payable, row.target_id)
        if target is not None:
            paid = Decimal(str(target.paid_amount or 0)) - Decimal(str(row.amount or 0))
            target.paid_amount = max(paid, Decimal("0.00"))
            refresh_status(target)
            if target.source_type == "PAYMENT_PLAN" and target.source_id:
                plan = db.get(ContractPaymentPlan, int(target.source_id))
                if plan is not None:
                    plan.settled_amount = max(
                        Decimal(str(plan.settled_amount or 0)) - Decimal(str(row.amount or 0)),
                        Decimal("0.00"),
                    )
                    plan.status = (
                        PlanStatus.PAID.value
                        if plan.settled_amount >= Decimal(str(plan.amount or 0))
                        else PlanStatus.PARTIAL.value
                        if plan.settled_amount > 0
                        else PlanStatus.UNPAID.value
                    )
        db.delete(row)
        count += 1
    if count:
        db.flush()
    return count


def mark_overdue(db: Session, company_id: int | None = None) -> int:
    """定时任务：把已到期未结清的应付标记为 OVERDUE。"""
    stmt = select(Payable).where(
        Payable.status.in_([PayableStatus.OPEN.value, PayableStatus.PARTIAL.value]),
        Payable.due_date.is_not(None),
        Payable.due_date < today(),
    )
    if company_id:
        stmt = stmt.where(Payable.company_id == company_id)
    rows = list(db.execute(stmt).scalars().all())
    for row in rows:
        row.status = PayableStatus.OVERDUE.value
    if rows:
        db.flush()
    return len(rows)


def vendor_stats(db: Session, vendor_id: int, on_date: date | None = None) -> dict[str, Any]:
    """供应商应付余额、逾期金额与最长逾期天数。"""
    on_date = on_date or today()
    rows = list(
        db.execute(
            select(Payable).where(
                Payable.vendor_id == vendor_id,
                Payable.status.in_(list(ACTIVE_STATUSES)),
            )
        )
        .scalars()
        .all()
    )
    balance = Decimal("0.00")
    overdue_amount = Decimal("0.00")
    max_overdue_days = 0
    for row in rows:
        open_amount = Decimal(str(row.amount or 0)) - Decimal(str(row.paid_amount or 0))
        if open_amount <= 0:
            continue
        balance += open_amount
        if row.due_date and row.due_date < on_date:
            overdue_amount += open_amount
            max_overdue_days = max(max_overdue_days, (on_date - row.due_date).days)
    return {
        "balance": balance,
        "overdue_amount": overdue_amount,
        "overdue_days": max_overdue_days,
    }
