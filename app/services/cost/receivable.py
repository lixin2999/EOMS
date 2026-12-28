"""应收账款：计收确认生成应收，收款登记后核销（支持部分核销与多收挂预收）。"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, NotFoundError
from app.core.pagination import PageParams
from app.core.scope import ScopeContext, scope_condition
from app.models.enums import ReceivableStatus
from app.models.finance import Receipt, Receivable, RevenueConfirm, Settlement
from app.models.iam import User
from app.models.platform import Customer
from app.services.common import company_code
from app.services.cost.ledger import ensure_period_open
from app.utils.datetime import now, to_date, today
from app.utils.money import to_decimal
from app.utils.numbering import next_no

ACTIVE_STATUSES = {
    ReceivableStatus.OPEN.value,
    ReceivableStatus.PARTIAL.value,
    ReceivableStatus.OVERDUE.value,
}


def _base_query(ctx: ScopeContext) -> Select:
    stmt = select(Receivable)
    condition = scope_condition(ctx, Receivable)
    return stmt.where(condition) if condition is not None else stmt


def refresh_status(item: Receivable, on_date: date | None = None) -> None:
    if item.status == ReceivableStatus.CANCELED.value:
        return
    amount = Decimal(str(item.amount or 0))
    received = Decimal(str(item.received_amount or 0))
    on_date = on_date or today()
    if received >= amount:
        item.status = ReceivableStatus.SETTLED.value
        return
    if item.due_date and item.due_date < on_date:
        item.status = ReceivableStatus.OVERDUE.value
    elif received > 0:
        item.status = ReceivableStatus.PARTIAL.value
    else:
        item.status = ReceivableStatus.OPEN.value


def list_receivables(
    db: Session,
    ctx: ScopeContext,
    params: PageParams,
    *,
    customer_id: int | None = None,
    contract_id: int | None = None,
    project_id: int | None = None,
    status: str | None = None,
) -> dict:
    stmt = _base_query(ctx)
    if customer_id:
        stmt = stmt.where(Receivable.customer_id == customer_id)
    if contract_id:
        stmt = stmt.where(Receivable.contract_id == contract_id)
    if project_id:
        stmt = stmt.where(Receivable.project_id == project_id)
    if status:
        stmt = stmt.where(Receivable.status == status)
    stmt = stmt.order_by(Receivable.id.desc())
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one())
    items = list(db.execute(stmt.limit(params.page_size).offset(params.offset)).scalars().all())
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


def get_receivable(db: Session, ctx: ScopeContext, receivable_id: int) -> Receivable:
    item = db.execute(_base_query(ctx).where(Receivable.id == receivable_id)).scalar_one_or_none()
    if item is None:
        raise NotFoundError("应收单不存在或无权访问")
    return item


def create_receivable(db: Session, user: User, ctx: ScopeContext, payload: dict[str, Any]) -> Receivable:
    customer = db.get(Customer, int(payload.get("customer_id") or 0))
    if customer is None or customer.company_id != user.company_id:
        raise BusinessRuleError("客户不存在")
    amount = to_decimal(payload.get("amount"), field_name="应收金额")
    if amount <= 0:
        raise BusinessRuleError("应收金额必须大于 0")
    due_date = to_date(payload.get("due_date")) or (today() + timedelta(days=int(customer.payment_term_days or 0)))
    item = Receivable(
        company_id=user.company_id,
        dept_id=user.dept_id,
        project_id=payload.get("project_id"),
        creator_id=user.id,
        no=next_no(db, "AR", company_code=company_code(db, user.company_id), period=now().strftime("%Y%m")),
        customer_id=customer.id,
        contract_id=payload.get("contract_id"),
        source_type="MANUAL",
        source_id=None,
        amount=amount,
        received_amount=Decimal("0.00"),
        due_date=due_date,
        currency=str(payload.get("currency") or "CNY")[:8],
        remark=(payload.get("remark") or "")[:1000],
        status=ReceivableStatus.OPEN.value,
    )
    refresh_status(item)
    db.add(item)
    db.flush()
    from app.services.iam.audit import snapshot, write_audit

    write_audit(
        db,
        user=user,
        action="CREATE_RECEIVABLE",
        target_type="RECEIVABLE",
        target_id=item.id,
        after=snapshot(item),
    )
    return item


def create_from_revenue(db: Session, revenue: RevenueConfirm, operator: User | None = None) -> Receivable:
    """计收确认后生成应收账款，到期日按客户账期推导。"""
    existing = db.execute(
        select(Receivable).where(
            Receivable.source_type == "REVENUE", Receivable.source_id == revenue.id
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    customer = db.get(Customer, revenue.customer_id) if revenue.customer_id else None
    term = int(customer.payment_term_days or 0) if customer is not None else 0
    due_date = (revenue.confirm_date + timedelta(days=term)) if revenue.confirm_date else None
    item = Receivable(
        company_id=revenue.company_id,
        dept_id=revenue.dept_id,
        project_id=revenue.project_id,
        creator_id=operator.id if operator else revenue.creator_id,
        no=next_no(db, "AR", company_code=company_code(db, revenue.company_id), period=now().strftime("%Y%m")),
        customer_id=revenue.customer_id,
        contract_id=revenue.contract_id,
        source_type="REVENUE",
        source_id=revenue.id,
        amount=Decimal(str(revenue.amount or 0)),
        received_amount=Decimal("0.00"),
        due_date=due_date,
        currency=revenue.currency,
        remark=f"计收确认生成：{revenue.no}"[:1000],
        status=ReceivableStatus.OPEN.value,
    )
    refresh_status(item)
    db.add(item)
    db.flush()
    return item


def cancel_from_revenue(db: Session, revenue: RevenueConfirm) -> Receivable | None:
    item = db.execute(
        select(Receivable).where(
            Receivable.source_type == "REVENUE", Receivable.source_id == revenue.id
        )
    ).scalar_one_or_none()
    if item is None:
        return None
    if Decimal(str(item.received_amount or 0)) > 0:
        raise BusinessRuleError("该计收对应的应收已核销，不能取消")
    item.status = ReceivableStatus.CANCELED.value
    db.flush()
    return item


def apply_receipt(
    db: Session,
    receipt: Receipt,
    user: User | None,
    *,
    receivable_id: int | None = None,
) -> Decimal:
    """收款核销应收：支持指定应收单或按客户/合同 FIFO 自动核销，多收挂预收。"""
    if receipt.status != "REGISTERED":
        return Decimal("0.00")
    existing = db.execute(
        select(Settlement.id).where(
            Settlement.biz_type == "RECEIPT", Settlement.source_id == receipt.id
        )
    ).first()
    if existing is not None:
        return Decimal("0.00")
    ensure_period_open(db, receipt.company_id, receipt.receipt_date)

    cash = Decimal(str(receipt.amount or 0))
    if cash <= 0:
        return Decimal("0.00")

    if receivable_id:
        target = db.get(Receivable, int(receivable_id))
        if target is None or target.company_id != receipt.company_id:
            raise BusinessRuleError("应收单不存在")
        if target.status == ReceivableStatus.CANCELED.value:
            raise BusinessRuleError("应收单已取消，不能核销")
        if receipt.customer_id and target.customer_id and receipt.customer_id != target.customer_id:
            raise BusinessRuleError("收款客户与应收客户不一致")
        if receipt.contract_id and target.contract_id and receipt.contract_id != target.contract_id:
            raise BusinessRuleError("收款合同与应收合同不一致")
        candidates = [target]
    else:
        stmt = select(Receivable).where(
            Receivable.company_id == receipt.company_id,
            Receivable.status.in_(list(ACTIVE_STATUSES)),
        )
        if receipt.contract_id:
            stmt = stmt.where(Receivable.contract_id == receipt.contract_id)
        elif receipt.customer_id:
            stmt = stmt.where(Receivable.customer_id == receipt.customer_id)
        else:
            return Decimal("0.00")
        candidates = list(
            db.execute(
                stmt.order_by(Receivable.due_date.is_(None), Receivable.due_date, Receivable.id)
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
        remaining = Decimal(str(target.amount or 0)) - Decimal(str(target.received_amount or 0))
        if remaining <= 0:
            continue
        applied = min(cash, remaining)
        target.received_amount = Decimal(str(target.received_amount or 0)) + applied
        refresh_status(target)
        db.add(
            Settlement(
                company_id=receipt.company_id,
                biz_type="RECEIPT",
                source_id=receipt.id,
                target_id=target.id,
                amount=applied,
                settle_date=receipt.receipt_date,
                operator_id=user.id if user else receipt.creator_id,
                remark=f"收款核销：{receipt.no}"[:255],
            )
        )
        applied_total += applied
        cash -= applied

    advance = Decimal(str(receipt.advance_amount or 0))
    if cash > 0 and (applied_total > 0 or receivable_id):
        receipt.advance_amount = advance + cash
        tip = f"｜多收 {cash} 元挂预收"
        remark = receipt.remark or ""
        if tip not in remark:
            receipt.remark = (remark + tip)[:1000]
    db.flush()
    return applied_total


def reverse_receipt(db: Session, receipt: Receipt) -> int:
    """作废收款时冲回已核销金额，恢复应收余额。"""
    rows = list(
        db.execute(
            select(Settlement).where(
                Settlement.biz_type == "RECEIPT", Settlement.source_id == receipt.id
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for row in rows:
        target = db.get(Receivable, row.target_id)
        if target is not None:
            received = Decimal(str(target.received_amount or 0)) - Decimal(str(row.amount or 0))
            target.received_amount = max(received, Decimal("0.00"))
            refresh_status(target)
        db.delete(row)
        count += 1
    receipt.advance_amount = Decimal("0.00")
    db.flush()
    return count


def mark_overdue(db: Session, company_id: int | None = None) -> int:
    """定时任务：把已到期未结清的应收标记为 OVERDUE。"""
    stmt = select(Receivable).where(
        Receivable.status.in_([ReceivableStatus.OPEN.value, ReceivableStatus.PARTIAL.value]),
        Receivable.due_date.is_not(None),
        Receivable.due_date < today(),
    )
    if company_id:
        stmt = stmt.where(Receivable.company_id == company_id)
    rows = list(db.execute(stmt).scalars().all())
    for row in rows:
        row.status = ReceivableStatus.OVERDUE.value
    if rows:
        db.flush()
    return len(rows)


def customer_stats(db: Session, customer_id: int, on_date: date | None = None) -> dict[str, Any]:
    """客户应收余额、逾期金额与最长逾期天数（用于信用视图）。"""
    on_date = on_date or today()
    rows = list(
        db.execute(
            select(Receivable).where(
                Receivable.customer_id == customer_id,
                Receivable.status.in_(list(ACTIVE_STATUSES)),
            )
        )
        .scalars()
        .all()
    )
    balance = Decimal("0.00")
    overdue_amount = Decimal("0.00")
    max_overdue_days = 0
    for row in rows:
        open_amount = Decimal(str(row.amount or 0)) - Decimal(str(row.received_amount or 0))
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
