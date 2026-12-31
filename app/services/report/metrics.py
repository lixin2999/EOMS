"""报表指标口径唯一事实来源。

所有指标（营收/成本/现金流/利润/供应商支出/审批效率）在此定义，
API、导出与快照任务共用，避免口径漂移。
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import Select, and_, case, func, or_, select
from sqlalchemy.orm import Session

from app.core.scope import ScopeContext, apply_scope
from app.models.contract import ContractPaymentPlan
from app.models.customer import CustomerLead, CustomerOpportunity
from app.models.enums import CONTRACT_CATEGORY_LABELS, OPPORTUNITY_STAGE_LABELS, DataScope, OpportunityStage
from app.models.finance import CostRecord, Payment, ProjectPnl, Receipt, Receivable, RevenueConfirm
from app.models.iam import User
from app.models.platform import Customer
from app.models.project import Project
from app.models.vendor import Contract, Vendor, VendorProject
from app.models.workflow import WorkflowInstance, WorkflowTask
from app.utils.datetime import now, today

ZERO = Decimal("0.00")
CASH_TYPES = ("PAYMENT", "EXPENSE")


def money(value: Any) -> Decimal:
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


def _scope(stmt: Select, ctx: ScopeContext, model: Any, *, project_attr: str = "project_id") -> Select:
    company_col = getattr(model, "company_id", None)
    if company_col is not None and not ctx.is_super:
        stmt = stmt.where(company_col == ctx.company_id)
    if ctx.is_super or ctx.has_all:
        return stmt
    branches = []
    dept_col = getattr(model, "dept_id", None)
    project_col = getattr(model, project_attr) if project_attr else None
    if ctx.dept_ids and dept_col is not None and (
        DataScope.DEPT.value in ctx.scopes or DataScope.DEPT_TREE.value in ctx.scopes
    ):
        branches.append(dept_col.in_(ctx.dept_ids))
    if DataScope.PROJECT.value in ctx.scopes and project_col is not None and ctx.project_ids:
        branches.append(project_col.in_(ctx.project_ids))
    if branches:
        return stmt.where(or_(*branches))
    # 仅 SELF 或无项目范围：按项目成员收敛，无项目则不可见
    if project_col is not None and ctx.project_ids:
        return stmt.where(project_col.in_(ctx.project_ids))
    return stmt.where(model.id == -1)


def period_range(year: int) -> tuple[str, str]:
    return f"{year}-01", f"{year}-12"


def _month_range(start: str | None, end: str | None) -> tuple[str, str]:
    current = today()
    return start or f"{current.year}-01", end or f"{current.year}-12"


def cost_totals(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    project_id: int | None = None,
) -> dict[str, Decimal]:
    start, end = _month_range(start, end)
    stmt = (
        select(CostRecord.biz_type, func.coalesce(func.sum(CostRecord.amount), 0))
        .where(
            CostRecord.period >= start,
            CostRecord.period <= end,
            CostRecord.status == "ACTIVE",
            CostRecord.is_reversal.is_(False),
        )
        .group_by(CostRecord.biz_type)
    )
    if project_id:
        stmt = stmt.where(CostRecord.project_id == project_id)
    stmt = _scope(stmt, ctx, CostRecord)
    raw = {row[0]: money(row[1]) for row in db.execute(stmt).all()}
    return {
        "revenue": raw.get("RECEIVABLE", ZERO),
        "receipt": raw.get("RECEIPT", ZERO),
        "payment": raw.get("PAYMENT", ZERO),
        "expense": raw.get("EXPENSE", ZERO),
    }


def monthly_trend(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    project_id: int | None = None,
) -> list[dict]:
    start, end = _month_range(start, end)
    stmt = (
        select(CostRecord.period, CostRecord.biz_type, func.coalesce(func.sum(CostRecord.amount), 0))
        .where(
            CostRecord.period >= start,
            CostRecord.period <= end,
            CostRecord.status == "ACTIVE",
            CostRecord.is_reversal.is_(False),
        )
        .group_by(CostRecord.period, CostRecord.biz_type)
        .order_by(CostRecord.period)
    )
    if project_id:
        stmt = stmt.where(CostRecord.project_id == project_id)
    stmt = _scope(stmt, ctx, CostRecord)
    buckets: dict[str, dict[str, Decimal]] = {}
    for period, biz_type, amount in db.execute(stmt).all():
        bucket = buckets.setdefault(period, {})
        bucket[biz_type] = bucket.get(biz_type, ZERO) + money(amount)
    result = []
    for period in sorted(buckets):
        bucket = buckets[period]
        revenue = bucket.get("RECEIVABLE", ZERO)
        payment = bucket.get("PAYMENT", ZERO)
        expense = bucket.get("EXPENSE", ZERO)
        cost = payment + expense
        result.append(
            {
                "period": period,
                "revenue": float(revenue),
                "payment": float(payment),
                "expense": float(expense),
                "cost": float(cost),
                "profit": float(revenue - cost),
                "receipt": float(bucket.get("RECEIPT", ZERO)),
                "cash_in": float(bucket.get("RECEIPT", ZERO)),
                "cash_out": float(payment + expense),
            }
        )
    return result


def _cashflow_by_month(
    db: Session, ctx: ScopeContext, start: str, end: str, project_id: int | None
) -> dict[str, dict[str, Decimal]]:
    stmt = (
        select(CostRecord.biz_type, CostRecord.period, func.coalesce(func.sum(CostRecord.amount), 0))
        .where(
            CostRecord.period >= start,
            CostRecord.period <= end,
            CostRecord.status == "ACTIVE",
            CostRecord.biz_type.in_(["RECEIPT", "PAYMENT", "EXPENSE"]),
        )
        .group_by(CostRecord.biz_type, CostRecord.period)
    )
    if project_id:
        stmt = stmt.where(CostRecord.project_id == project_id)
    stmt = _scope(stmt, ctx, CostRecord)
    buckets: dict[str, dict[str, Decimal]] = {}
    for biz_type, period, amount in db.execute(stmt).all():
        bucket = buckets.setdefault(period, {})
        bucket[biz_type] = bucket.get(biz_type, ZERO) + money(amount)
    return buckets


def overview(db: Session, ctx: ScopeContext, *, year: int | None = None) -> dict:
    year = year or today().year
    start, end = period_range(year)
    totals = cost_totals(db, ctx, start=start, end=end)
    cost = totals["payment"] + totals["expense"]
    profit = totals["revenue"] - cost
    project_stmt = select(func.count(Project.id)).where(Project.status.in_(["ACTIVE", "PENDING", "SUSPENDED"]))
    project_stmt = _scope(project_stmt, ctx, Project, project_attr="id")
    project_count = int(db.execute(project_stmt).scalar_one() or 0)
    receivable_balance = totals["revenue"] - totals["receipt"]
    payable_stmt = select(
        func.coalesce(func.sum(VendorProject.contract_amount), 0),
        func.coalesce(func.sum(VendorProject.paid_amount), 0),
    )
    payable_stmt = _scope(payable_stmt, ctx, VendorProject)
    contract_amount, paid_amount = db.execute(payable_stmt).one()
    trend = monthly_trend(db, ctx, start=start, end=end)
    return {
        "year": year,
        "revenue": float(totals["revenue"]),
        "cost": float(cost),
        "payment": float(totals["payment"]),
        "expense": float(totals["expense"]),
        "gross_profit": float(profit),
        "gross_margin": round(float(profit / totals["revenue"] * 100), 2) if totals["revenue"] else 0.0,
        "receipt": float(totals["receipt"]),
        "receivable_balance": float(receivable_balance),
        "payable_balance": float(money(contract_amount) - money(paid_amount)),
        "project_count": project_count,
        "monthly": trend,
    }


def revenue_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    group_by: str = "period",
) -> dict:
    start, end = _month_range(start, end)
    group_columns = {
        "period": RevenueConfirm.period,
        "project": RevenueConfirm.project_id,
        "customer": RevenueConfirm.customer_id,
    }
    group_by = group_by if group_by in group_columns else "period"
    group_column = group_columns[group_by]
    stmt = select(
        group_column,
        func.coalesce(func.sum(RevenueConfirm.amount), 0),
        func.count(RevenueConfirm.id),
    ).where(
        RevenueConfirm.status == "CONFIRMED",
        RevenueConfirm.period >= start,
        RevenueConfirm.period <= end,
    )
    stmt = _scope(stmt, ctx, RevenueConfirm)
    stmt = stmt.group_by(group_column).order_by(group_column)
    rows = db.execute(stmt).all()
    items = []
    for key, amount, count in rows:
        items.append(
            {
                "key": str(key),
                "period": key if group_by == "period" else None,
                "project_id": key if group_by == "project" else None,
                "customer_id": key if group_by == "customer" else None,
                "amount": float(money(amount)),
                "count": int(count),
            }
        )
    total = sum(money(row[1]) for row in rows)
    return {"start": start, "end": end, "group_by": group_by, "total": float(total), "items": items}


def cashflow_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    project_id: int | None = None,
) -> dict:
    start, end = _month_range(start, end)
    buckets = _cashflow_by_month(db, ctx, start, end, project_id)
    rows = []
    cumulative = ZERO
    for period in sorted(buckets):
        bucket = buckets[period]
        inflow = bucket.get("RECEIPT", ZERO)
        outflow = bucket.get("PAYMENT", ZERO) + bucket.get("EXPENSE", ZERO)
        net = inflow - outflow
        cumulative += net
        rows.append(
            {
                "period": period,
                "inflow": float(inflow),
                "outflow": float(outflow),
                "net": float(net),
                "cumulative": float(cumulative),
            }
        )
    return {
        "start": start,
        "end": end,
        "total_inflow": float(sum(money(row["inflow"]) for row in rows)),
        "total_outflow": float(sum(money(row["outflow"]) for row in rows)),
        "net": float(sum(money(row["net"]) for row in rows)),
        "items": rows,
    }


def profit_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    project_id: int | None = None,
    group_by: str = "period",
) -> dict:
    start, end = _month_range(start, end)
    trend = monthly_trend(db, ctx, start=start, end=end, project_id=project_id)
    revenue = sum(money(row["revenue"]) for row in trend)
    cost = sum(money(row["cost"]) for row in trend)
    profit = revenue - cost
    if group_by == "project":
        stmt = (
            select(
                CostRecord.project_id,
                CostRecord.biz_type,
                func.coalesce(func.sum(CostRecord.amount), 0),
            )
            .where(
                CostRecord.period >= start,
                CostRecord.period <= end,
                CostRecord.status == "ACTIVE",
            )
            .group_by(CostRecord.project_id, CostRecord.biz_type)
        )
        if project_id:
            stmt = stmt.where(CostRecord.project_id == project_id)
        stmt = _scope(stmt, ctx, CostRecord)
        grouped: dict[int | None, dict[str, Decimal]] = {}
        for pid, biz_type, amount in db.execute(stmt).all():
            grouped.setdefault(pid, {})[biz_type] = money(amount)
        detail = []
        for pid, values in grouped.items():
            item_revenue = values.get("RECEIVABLE", ZERO)
            item_cost = values.get("PAYMENT", ZERO) + values.get("EXPENSE", ZERO)
            detail.append(
                {
                    "project_id": pid,
                    "revenue": float(item_revenue),
                    "cost": float(item_cost),
                    "profit": float(item_revenue - item_cost),
                    "margin": round(float((item_revenue - item_cost) / item_revenue * 100), 2) if item_revenue else 0.0,
                }
            )
        detail.sort(key=lambda item: item["profit"] or 0.0, reverse=True)
    else:
        detail = trend
    return {
        "start": start,
        "end": end,
        "revenue": float(revenue),
        "cost": float(cost),
        "profit": float(profit),
        "margin": round(float(profit / revenue * 100), 2) if revenue else 0.0,
        "items": detail,
    }


def project_pnl_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    project_id: int | None = None,
) -> dict:
    start, end = _month_range(start, end)
    stmt = select(ProjectPnl).where(ProjectPnl.period >= start, ProjectPnl.period <= end)
    if project_id:
        stmt = stmt.where(ProjectPnl.project_id == project_id)
    stmt = _scope(stmt, ctx, ProjectPnl)
    rows = list(db.execute(stmt.order_by(ProjectPnl.period, ProjectPnl.project_id)).scalars().all())
    if not rows:
        # 快照尚未生成时回退实时聚合
        return profit_report(db, ctx, start=start, end=end, project_id=project_id, group_by="project")
    # 快照为「截至当期」的累计口径，同一项目只取区间内最新一期，避免重复累计
    latest: dict[int, ProjectPnl] = {}
    for item in rows:
        current = latest.get(item.project_id)
        if current is None or (item.period, item.id) > (current.period, current.id):
            latest[item.project_id] = item
    rows = [latest[key] for key in sorted(latest)]
    project_map = {
        item.id: item
        for item in db.execute(select(Project).where(Project.id.in_(list(latest)))).scalars().all()
    }
    return {
        "start": start,
        "end": end,
        "items": [
            {
                "project_id": item.project_id,
                "project_no": project_map[item.project_id].no if item.project_id in project_map else "",
                "project_name": project_map[item.project_id].name if item.project_id in project_map else "",
                "dept_id": item.dept_id,
                "period": item.period,
                "revenue": float(item.revenue),
                "cost": float(item.cost),
                "expense": float(item.expense),
                "gross_profit": float(item.gross_profit),
                "gross_margin": float(item.gross_margin),
                "budget_amount": float(item.budget_amount),
                "cost_variance": float(item.cost_variance),
                "milestone_rate": float(item.milestone_rate),
            }
            for item in rows
        ],
    }


def vendor_spend_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    start, end = _month_range(start, end)
    stmt = (
        select(
            CostRecord.vendor_id,
            func.coalesce(func.sum(CostRecord.amount), 0),
            func.count(CostRecord.id),
        )
        .where(
            CostRecord.period >= start,
            CostRecord.period <= end,
            CostRecord.status == "ACTIVE",
            CostRecord.biz_type.in_(["PAYMENT", "EXPENSE"]),
            CostRecord.vendor_id.is_not(None),
        )
        .group_by(CostRecord.vendor_id)
    )
    stmt = _scope(stmt, ctx, CostRecord)
    spend = {vendor_id: (money(amount), int(count)) for vendor_id, amount, count in db.execute(stmt).all()}
    vendor_ids = list(spend)
    vendors = {
        vendor.id: vendor
        for vendor in db.execute(select(Vendor).where(Vendor.id.in_(vendor_ids))).scalars().all()
    } if vendor_ids else {}
    contract_rows = db.execute(
        select(Contract.vendor_id, func.coalesce(func.sum(Contract.amount), 0))
        .where(Contract.vendor_id.in_(vendor_ids))
        .group_by(Contract.vendor_id)
    ).all() if vendor_ids else []
    contracts = {vendor_id: money(amount) for vendor_id, amount in contract_rows}
    items = []
    total = sum(value[0] for value in spend.values())
    for vendor_id, (amount, count) in spend.items():
        vendor = vendors.get(vendor_id)
        items.append(
            {
                "vendor_id": vendor_id,
                "vendor_name": vendor.name if vendor else f"供应商#{vendor_id}",
                "level": vendor.level if vendor else "",
                "score": float(vendor.score or 0) if vendor else 0.0,
                "spend": float(amount),
                "count": count,
                "contract_amount": float(contracts.get(vendor_id, ZERO)),
                "ratio": round(float(amount / total * 100), 2) if total else 0.0,
            }
        )
    items.sort(key=lambda item: item["spend"], reverse=True)
    return {"start": start, "end": end, "total": float(total), "items": items}


def _empty_bucket() -> dict[str, Any]:
    return {
        "total": 0,
        "approved": 0,
        "rejected": 0,
        "hours": Decimal("0"),
        "overdue": 0,
        "tasks": 0,
    }


def approval_efficiency(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """审批效率：实例与任务均在 SQL 侧聚合，避免全量载入 ORM 对象。"""
    start, end = _month_range(start, end)
    start_date = date(int(start[:4]), int(start[5:7]), 1)
    end_year, end_month = int(end[:4]), int(end[5:7])
    end_exclusive = date(end_year + 1, 1, 1) if end_month == 12 else date(end_year, end_month + 1, 1)
    range_cond = [
        WorkflowInstance.start_at >= start_date,
        WorkflowInstance.start_at < end_exclusive,
    ]
    now_ts = now()

    instance_stmt = (
        select(
            WorkflowInstance.biz_type,
            WorkflowInstance.status,
            func.count(WorkflowInstance.id),
            func.coalesce(func.sum(_hours_expr(db)), 0),
        )
        .where(*range_cond)
        .group_by(WorkflowInstance.biz_type, WorkflowInstance.status)
    )
    instance_stmt = _scope(instance_stmt, ctx, WorkflowInstance)

    # 超时判定：待办已过期，或已办但完成时间晚于截止时间。
    overdue_expr = case(
        (
            or_(
                (WorkflowTask.status == "PENDING")
                & WorkflowTask.due_at.is_not(None)
                & (WorkflowTask.due_at < now_ts),
                WorkflowTask.due_at.is_not(None)
                & WorkflowTask.finish_at.is_not(None)
                & (WorkflowTask.finish_at > WorkflowTask.due_at),
            ),
            1,
        ),
        else_=0,
    )
    task_stmt = (
        select(
            WorkflowInstance.biz_type,
            func.count(WorkflowTask.id),
            func.coalesce(func.sum(overdue_expr), 0),
        )
        .join(WorkflowInstance, WorkflowInstance.id == WorkflowTask.instance_id)
        .where(*range_cond)
        .group_by(WorkflowInstance.biz_type)
    )
    task_stmt = _scope(task_stmt, ctx, WorkflowInstance)

    buckets: dict[str, dict] = {}
    for biz_type, status, count, hours_sum in db.execute(instance_stmt).all():
        bucket = buckets.setdefault(biz_type, _empty_bucket())
        bucket["total"] += int(count or 0)
        if status == "APPROVED":
            bucket["approved"] = int(count or 0)
        elif status == "REJECTED":
            bucket["rejected"] = int(count or 0)
        bucket["hours"] += Decimal(str(hours_sum or 0))
    for biz_type, task_count, overdue_count in db.execute(task_stmt).all():
        bucket = buckets.setdefault(biz_type, _empty_bucket())
        bucket["tasks"] = int(task_count or 0)
        bucket["overdue"] = int(overdue_count or 0)

    items = []
    for biz_type, bucket in buckets.items():
        finished = bucket["approved"] + bucket["rejected"]
        # 超时率分母取该类型任务数，避免不同业务类型的任务量差异扭曲口径。
        tasks_count = bucket["tasks"]
        items.append(
            {
                "biz_type": biz_type,
                "total": bucket["total"],
                "approved": bucket["approved"],
                "rejected": bucket["rejected"],
                "avg_hours": round(float(bucket["hours"] / finished), 2) if finished else 0.0,
                "reject_rate": round(bucket["rejected"] / finished * 100, 2) if finished else 0.0,
                "overdue_tasks": bucket["overdue"],
                "overdue_rate": round(bucket["overdue"] / tasks_count * 100, 2) if tasks_count else 0.0,
            }
        )
    items.sort(key=lambda item: item["total"], reverse=True)
    finished_total = sum(item["approved"] + item["rejected"] for item in items)
    weighted_hours = sum(
        item["avg_hours"] * (item["approved"] + item["rejected"]) for item in items
    )
    return {
        "start": start,
        "end": end,
        "total_instances": sum(item["total"] for item in items),
        "avg_hours": round(weighted_hours / finished_total, 2) if finished_total else 0.0,
        "items": items,
    }


def _hours_expr(db: Session) -> Any:
    """审批耗时（小时）的方言表达式：PG 用 epoch 差，SQLite 用 julianday 差。"""
    if db.get_bind().dialect.name == "sqlite":
        return (
            func.julianday(WorkflowInstance.finish_at) - func.julianday(WorkflowInstance.start_at)
        ) * 24
    return func.extract("epoch", WorkflowInstance.finish_at - WorkflowInstance.start_at) / 3600


def _shift_months(period: str, months: int) -> str:
    total = int(period[:4]) * 12 + (int(period[5:7]) - 1) + months
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _month_bounds(start: str, end: str) -> tuple[date, date]:
    """返回 [start 月初, end 次月初) 的日期边界。"""
    start_date = date(int(start[:4]), int(start[5:7]), 1)
    end_year, end_month = int(end[:4]), int(end[5:7])
    end_exclusive = date(end_year + 1, 1, 1) if end_month == 12 else date(end_year, end_month + 1, 1)
    return start_date, end_exclusive


def _same_company(stmt: Select, ctx: ScopeContext, model: Any) -> Select:
    """子查询幂等：父实体已做数据域过滤，子查询仅需收敛到本公司。"""
    if ctx.is_super:
        return stmt
    return stmt.where(model.company_id == ctx.company_id)


def _revenue_bucket() -> dict[str, Any]:
    return {
        "contract": ZERO,
        "revenue": ZERO,
        "receipt": ZERO,
        "cost": ZERO,
        "prev": ZERO,
        "customers": set(),
    }


def customer_revenue_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    group_by: str = "customer",
) -> dict:
    """客户营收分析：合同额、计收、收款、毛利率与同比，维度支持客户/行业/等级/期间。"""
    start, end = _month_range(start, end)
    start_date, end_exclusive = _month_bounds(start, end)
    prev_start, prev_end = _shift_months(start, -12), _shift_months(end, -12)
    group_by = group_by if group_by in {"customer", "industry", "level", "period"} else "customer"

    revenue_stmt = (
        select(RevenueConfirm.customer_id, func.coalesce(func.sum(RevenueConfirm.amount), 0))
        .where(
            RevenueConfirm.status == "CONFIRMED",
            RevenueConfirm.period >= start,
            RevenueConfirm.period <= end,
            RevenueConfirm.customer_id.is_not(None),
        )
        .group_by(RevenueConfirm.customer_id)
    )
    revenue = {cid: money(amount) for cid, amount in db.execute(_scope(revenue_stmt, ctx, RevenueConfirm)).all()}

    prev_stmt = (
        select(RevenueConfirm.customer_id, func.coalesce(func.sum(RevenueConfirm.amount), 0))
        .where(
            RevenueConfirm.status == "CONFIRMED",
            RevenueConfirm.period >= prev_start,
            RevenueConfirm.period <= prev_end,
            RevenueConfirm.customer_id.is_not(None),
        )
        .group_by(RevenueConfirm.customer_id)
    )
    prev_revenue = {cid: money(amount) for cid, amount in db.execute(_scope(prev_stmt, ctx, RevenueConfirm)).all()}

    receipt_stmt = (
        select(Receipt.customer_id, func.coalesce(func.sum(Receipt.amount), 0))
        .where(
            Receipt.status == "REGISTERED",
            Receipt.receipt_date >= start_date,
            Receipt.receipt_date < end_exclusive,
            Receipt.customer_id.is_not(None),
        )
        .group_by(Receipt.customer_id)
    )
    receipts = {cid: money(amount) for cid, amount in db.execute(_scope(receipt_stmt, ctx, Receipt)).all()}

    cost_stmt = (
        select(Project.customer_id, func.coalesce(func.sum(CostRecord.amount), 0))
        .join(Project, Project.id == CostRecord.project_id)
        .where(
            CostRecord.period >= start,
            CostRecord.period <= end,
            CostRecord.status == "ACTIVE",
            CostRecord.is_reversal.is_(False),
            CostRecord.biz_type.in_(["PAYMENT", "EXPENSE"]),
            Project.customer_id.is_not(None),
        )
        .group_by(Project.customer_id)
    )
    costs = {cid: money(amount) for cid, amount in db.execute(_scope(cost_stmt, ctx, CostRecord)).all()}

    contract_stmt = (
        select(Contract.customer_id, func.coalesce(func.sum(Contract.amount), 0))
        .where(
            Contract.customer_id.is_not(None),
            Contract.status.notin_(["DRAFT", "TERMINATED", "CANCELED"]),
            or_(
                Contract.sign_date.is_(None),
                and_(Contract.sign_date >= start_date, Contract.sign_date < end_exclusive),
            ),
        )
        .group_by(Contract.customer_id)
    )
    contracts = {cid: money(amount) for cid, amount in db.execute(_scope(contract_stmt, ctx, Contract)).all()}

    if group_by == "period":
        buckets: dict[str, dict[str, Any]] = {}
        rev_by_period = (
            select(RevenueConfirm.period, func.coalesce(func.sum(RevenueConfirm.amount), 0))
            .where(
                RevenueConfirm.status == "CONFIRMED",
                RevenueConfirm.period >= start,
                RevenueConfirm.period <= end,
            )
            .group_by(RevenueConfirm.period)
        )
        for period, amount in db.execute(_scope(rev_by_period, ctx, RevenueConfirm)).all():
            buckets.setdefault(period, _revenue_bucket())["revenue"] += money(amount)
        prev_by_period = (
            select(RevenueConfirm.period, func.coalesce(func.sum(RevenueConfirm.amount), 0))
            .where(
                RevenueConfirm.status == "CONFIRMED",
                RevenueConfirm.period >= prev_start,
                RevenueConfirm.period <= prev_end,
            )
            .group_by(RevenueConfirm.period)
        )
        for period, amount in db.execute(_scope(prev_by_period, ctx, RevenueConfirm)).all():
            target = _shift_months(period, 12)
            if start <= target <= end:
                buckets.setdefault(target, _revenue_bucket())["prev"] += money(amount)
        receipt_rows = (
            select(Receipt.receipt_date, Receipt.amount)
            .where(
                Receipt.status == "REGISTERED",
                Receipt.receipt_date >= start_date,
                Receipt.receipt_date < end_exclusive,
            )
            .order_by(Receipt.receipt_date)
        )
        for receipt_date, amount in db.execute(_scope(receipt_rows, ctx, Receipt)).all():
            if receipt_date is None:
                continue
            period = f"{receipt_date.year:04d}-{receipt_date.month:02d}"
            buckets.setdefault(period, _revenue_bucket())["receipt"] += money(amount)
        cost_by_period = (
            select(CostRecord.period, func.coalesce(func.sum(CostRecord.amount), 0))
            .where(
                CostRecord.period >= start,
                CostRecord.period <= end,
                CostRecord.status == "ACTIVE",
                CostRecord.is_reversal.is_(False),
                CostRecord.biz_type.in_(["PAYMENT", "EXPENSE"]),
            )
            .group_by(CostRecord.period)
        )
        for period, amount in db.execute(_scope(cost_by_period, ctx, CostRecord)).all():
            buckets.setdefault(period, _revenue_bucket())["cost"] += money(amount)
        contract_rows = (
            select(Contract.sign_date, Contract.amount)
            .where(
                Contract.customer_id.is_not(None),
                Contract.status.notin_(["DRAFT", "TERMINATED", "CANCELED"]),
                Contract.sign_date >= start_date,
                Contract.sign_date < end_exclusive,
            )
            .order_by(Contract.sign_date)
        )
        for sign_date, amount in db.execute(_scope(contract_rows, ctx, Contract)).all():
            period = f"{sign_date.year:04d}-{sign_date.month:02d}"
            buckets.setdefault(period, _revenue_bucket())["contract"] += money(amount)
        periods = []
        cursor = start
        while cursor <= end:
            periods.append(cursor)
            cursor = _shift_months(cursor, 1)
        items = [
            _revenue_row(period, buckets.get(period, _revenue_bucket()), {"period": period})
            for period in periods
        ]
    else:
        customer_ids = {cid for source in (revenue, prev_revenue, receipts, costs, contracts) for cid in source}
        customers = (
            {
                item.id: item
                for item in db.execute(select(Customer).where(Customer.id.in_(list(customer_ids)))).scalars().all()
            }
            if customer_ids
            else {}
        )
        agg: dict[Any, dict[str, Any]] = {}
        for cid in customer_ids:
            customer = customers.get(cid)
            if group_by == "industry":
                key: Any = (customer.industry if customer else None) or "未分类"
            elif group_by == "level":
                key = (customer.level if customer else None) or "未分级"
            else:
                key = cid
            bucket = agg.setdefault(key, _revenue_bucket())
            bucket["contract"] += contracts.get(cid, ZERO)
            bucket["revenue"] += revenue.get(cid, ZERO)
            bucket["receipt"] += receipts.get(cid, ZERO)
            bucket["cost"] += costs.get(cid, ZERO)
            bucket["prev"] += prev_revenue.get(cid, ZERO)
            bucket["customers"].add(cid)
        total_revenue = sum((value["revenue"] for value in agg.values()), ZERO)
        items = []
        for key, value in agg.items():
            if group_by == "customer":
                customer = customers.get(int(key))
                label = {
                    "customer_id": int(key),
                    "customer_name": customer.name if customer else f"客户#{key}",
                    "industry": (customer.industry or "") if customer else "",
                    "level": (customer.level or "") if customer else "",
                }
            elif group_by == "industry":
                label = {"industry": key, "customer_count": len(value["customers"])}
            else:
                label = {"level": key, "customer_count": len(value["customers"])}
            items.append(_revenue_row(key, value, label, total_revenue=total_revenue))
        items.sort(key=lambda row: row["revenue"], reverse=True)

    total = {
        "contract_amount": round(sum(row.get("contract_amount", 0.0) for row in items), 2),
        "revenue": round(sum(row.get("revenue", 0.0) for row in items), 2),
        "receipt": round(sum(row.get("receipt", 0.0) for row in items), 2),
        "cost": round(sum(row.get("cost", 0.0) for row in items), 2),
    }
    gross_profit = round(total["revenue"] - total["cost"], 2)
    return {
        "start": start,
        "end": end,
        "group_by": group_by,
        "total_contract_amount": total["contract_amount"],
        "total_revenue": total["revenue"],
        "total_receipt": total["receipt"],
        "total_cost": total["cost"],
        "total_gross_profit": gross_profit,
        "gross_margin": round(gross_profit / total["revenue"] * 100, 2) if total["revenue"] else 0.0,
        "items": items,
    }


def _revenue_row(
    key: Any,
    bucket: dict[str, Any],
    label: dict[str, Any],
    *,
    total_revenue: Decimal | None = None,
) -> dict:
    revenue = bucket["revenue"]
    prev = bucket["prev"]
    gross = revenue - bucket["cost"]
    row: dict[str, Any] = {
        "contract_amount": float(bucket["contract"]),
        "revenue": float(revenue),
        "receipt": float(bucket["receipt"]),
        "cost": float(bucket["cost"]),
        "gross_profit": float(gross),
        "gross_margin": round(float(gross / revenue * 100), 2) if revenue else 0.0,
        "yoy": round(float((revenue - prev) / prev * 100), 2) if prev else 0.0,
    }
    if total_revenue:
        row["ratio"] = round(float(revenue / total_revenue * 100), 2)
    else:
        row["ratio"] = 0.0
    return {**label, **row}


def receivable_aging_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
) -> dict:
    """应收账龄分析：按客户与账龄区间统计应收余额、逾期额、逾期率与坏账风险。"""
    start, end = _month_range(start, end)
    stmt = select(Receivable).where(Receivable.status.in_(["OPEN", "PARTIAL", "OVERDUE"]))
    rows = list(db.execute(_scope(stmt, ctx, Receivable)).scalars().all())
    on_date = today()
    bucket_names = ["未到期", "1-30天", "31-60天", "61-90天", "90天以上"]
    buckets: dict[str, dict[str, Any]] = {
        name: {"bucket": name, "amount": ZERO, "count": 0} for name in bucket_names
    }
    customers: dict[int, dict[str, Any]] = {}
    total_balance = ZERO
    total_overdue = ZERO
    for row in rows:
        balance = money(row.amount) - money(row.received_amount)
        if balance <= 0:
            continue
        overdue = bool(row.due_date and row.due_date < on_date)
        if overdue:
            days = (on_date - row.due_date).days
            if days <= 30:
                bucket_name = "1-30天"
            elif days <= 60:
                bucket_name = "31-60天"
            elif days <= 90:
                bucket_name = "61-90天"
            else:
                bucket_name = "90天以上"
        else:
            bucket_name = "未到期"
        buckets[bucket_name]["amount"] += balance
        buckets[bucket_name]["count"] += 1
        total_balance += balance
        if overdue:
            total_overdue += balance
        if row.customer_id is None:
            continue
        entry = customers.setdefault(
            row.customer_id,
            {
                "balance": ZERO,
                "overdue": ZERO,
                "max_overdue_days": 0,
                "buckets": dict.fromkeys(bucket_names, ZERO),
            },
        )
        entry["balance"] += balance
        entry["buckets"][bucket_name] += balance
        if overdue:
            entry["overdue"] += balance
            entry["max_overdue_days"] = max(entry["max_overdue_days"], (on_date - row.due_date).days)
    customer_map = (
        {
            item.id: item
            for item in db.execute(select(Customer).where(Customer.id.in_(list(customers)))).scalars().all()
        }
        if customers
        else {}
    )
    items: list[dict[str, Any]] = []
    for customer_id, value in customers.items():
        customer = customer_map.get(customer_id)
        balance = value["balance"]
        overdue = value["overdue"]
        overdue_rate = round(float(overdue / balance * 100), 2) if balance else 0.0
        if overdue > 0 and (value["buckets"]["90天以上"] > 0 or value["max_overdue_days"] > 90):
            risk_level = "HIGH"
        elif overdue > 0:
            risk_level = "MEDIUM"
        else:
            risk_level = "LOW"
        items.append(
            {
                "customer_id": customer_id,
                "customer_name": customer.name if customer else f"客户#{customer_id}",
                "balance": float(balance),
                "not_due": float(value["buckets"]["未到期"]),
                "overdue_1_30": float(value["buckets"]["1-30天"]),
                "overdue_31_60": float(value["buckets"]["31-60天"]),
                "overdue_61_90": float(value["buckets"]["61-90天"]),
                "overdue_over_90": float(value["buckets"]["90天以上"]),
                "overdue_amount": float(overdue),
                "overdue_rate": overdue_rate,
                "max_overdue_days": int(value["max_overdue_days"]),
                "risk_level": risk_level,
            }
        )
    items.sort(key=lambda row: row["balance"], reverse=True)
    return {
        "start": start,
        "end": end,
        "total_balance": float(total_balance),
        "total_overdue": float(total_overdue),
        "overdue_rate": round(float(total_overdue / total_balance * 100), 2) if total_balance else 0.0,
        "customer_count": len(items),
        "buckets": [
            {
                "bucket": name,
                "amount": float(buckets[name]["amount"]),
                "count": buckets[name]["count"],
                "ratio": round(float(buckets[name]["amount"] / total_balance * 100), 2) if total_balance else 0.0,
            }
            for name in bucket_names
        ],
        "items": items,
    }


def contract_exec_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    group_by: str = "category",
) -> dict:
    """合同执行与履约：合同额、已执行额、执行率、逾期付款计划数与到期合同数。"""
    start, end = _month_range(start, end)
    stmt = select(Contract).where(Contract.status.notin_(["DRAFT", "TERMINATED", "CANCELED"]))
    contracts = list(db.execute(_scope(stmt, ctx, Contract).order_by(Contract.id)).scalars().all())
    contract_ids = [item.id for item in contracts]
    receipts: dict[int, Decimal] = {}
    payments: dict[int, Decimal] = {}
    overdue_plans: dict[int, int] = {}
    if contract_ids:
        receipt_stmt = (
            select(Receipt.contract_id, func.coalesce(func.sum(Receipt.amount), 0))
            .where(Receipt.status == "REGISTERED", Receipt.contract_id.in_(contract_ids))
            .group_by(Receipt.contract_id)
        )
        receipts = {
            cid: money(amount) for cid, amount in db.execute(_same_company(receipt_stmt, ctx, Receipt)).all()
        }
        payment_stmt = (
            select(Payment.contract_id, func.coalesce(func.sum(Payment.amount), 0))
            .where(Payment.status == "PAID", Payment.contract_id.in_(contract_ids))
            .group_by(Payment.contract_id)
        )
        payments = {
            cid: money(amount) for cid, amount in db.execute(_same_company(payment_stmt, ctx, Payment)).all()
        }
        plan_stmt = (
            select(ContractPaymentPlan.contract_id, func.count(ContractPaymentPlan.id))
            .where(
                ContractPaymentPlan.contract_id.in_(contract_ids),
                ContractPaymentPlan.status != "PAID",
                ContractPaymentPlan.plan_date.is_not(None),
                ContractPaymentPlan.plan_date < today(),
            )
            .group_by(ContractPaymentPlan.contract_id)
        )
        overdue_plans = {cid: int(count) for cid, count in db.execute(plan_stmt).all()}

    soon = today() + timedelta(days=30)
    detail: list[dict[str, Any]] = []
    categories: dict[str, dict[str, Any]] = {}
    total_amount = ZERO
    total_executed = ZERO
    overdue_total = 0
    expiring_total = 0
    for contract in contracts:
        amount = money(contract.amount)
        executed = receipts.get(contract.id, ZERO) + payments.get(contract.id, ZERO)
        rate = round(float(executed / amount * 100), 2) if amount else 0.0
        expiry = contract.expiry_date or contract.end_date
        expiring = bool(expiry and today() <= expiry <= soon)
        plan_overdue = overdue_plans.get(contract.id, 0)
        total_amount += amount
        total_executed += executed
        overdue_total += plan_overdue
        if expiring:
            expiring_total += 1
        category = contract.category or "OTHER"
        bucket = categories.setdefault(
            category,
            {
                "category": category,
                "category_name": CONTRACT_CATEGORY_LABELS.get(category, category),
                "contract_count": 0,
                "amount": ZERO,
                "executed": ZERO,
                "overdue_plans": 0,
                "expiring_count": 0,
            },
        )
        bucket["contract_count"] += 1
        bucket["amount"] += amount
        bucket["executed"] += executed
        bucket["overdue_plans"] += plan_overdue
        if expiring:
            bucket["expiring_count"] += 1
        detail.append(
            {
                "contract_id": contract.id,
                "contract_no": contract.no,
                "contract_name": contract.name,
                "category": category,
                "category_name": CONTRACT_CATEGORY_LABELS.get(category, category),
                "status": contract.status,
                "amount": float(amount),
                "executed": float(executed),
                "exec_rate": rate,
                "overdue_plans": plan_overdue,
                "expiring": expiring,
            }
        )
    category_rows = []
    for bucket in categories.values():
        amount = bucket["amount"]
        executed = bucket["executed"]
        category_rows.append(
            {
                **{key: bucket[key] for key in ("category", "category_name", "contract_count")},
                "amount": float(amount),
                "executed": float(executed),
                "exec_rate": round(float(executed / amount * 100), 2) if amount else 0.0,
                "overdue_plans": bucket["overdue_plans"],
                "expiring_count": bucket["expiring_count"],
            }
        )
    category_rows.sort(key=lambda row: row["amount"], reverse=True)
    items = detail if group_by == "contract" else category_rows
    return {
        "start": start,
        "end": end,
        "group_by": "contract" if group_by == "contract" else "category",
        "total_contracts": len(detail),
        "total_amount": float(total_amount),
        "total_executed": float(total_executed),
        "exec_rate": round(float(total_executed / total_amount * 100), 2) if total_amount else 0.0,
        "overdue_plan_count": overdue_total,
        "expiring_count": expiring_total,
        "categories": category_rows,
        "contracts": detail,
        "items": items,
    }


def customer_concentration_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    top_n: int = 10,
) -> dict:
    """客户集中度：Top N 客户营收占比、CR5/CR10 与依赖度预警。"""
    start, end = _month_range(start, end)
    revenue_stmt = (
        select(RevenueConfirm.customer_id, func.coalesce(func.sum(RevenueConfirm.amount), 0))
        .where(
            RevenueConfirm.status == "CONFIRMED",
            RevenueConfirm.period >= start,
            RevenueConfirm.period <= end,
            RevenueConfirm.customer_id.is_not(None),
        )
        .group_by(RevenueConfirm.customer_id)
    )
    revenue = {
        int(cid): money(amount)
        for cid, amount in db.execute(_scope(revenue_stmt, ctx, RevenueConfirm)).all()
        if cid is not None
    }
    source = "REVENUE"
    if not revenue:
        start_date, end_exclusive = _month_bounds(start, end)
        receipt_stmt = (
            select(Receipt.customer_id, func.coalesce(func.sum(Receipt.amount), 0))
            .where(
                Receipt.status == "REGISTERED",
                Receipt.receipt_date >= start_date,
                Receipt.receipt_date < end_exclusive,
                Receipt.customer_id.is_not(None),
            )
            .group_by(Receipt.customer_id)
        )
        revenue = {
            int(cid): money(amount)
            for cid, amount in db.execute(_scope(receipt_stmt, ctx, Receipt)).all()
            if cid is not None
        }
        source = "RECEIPT"
    total = sum(revenue.values(), ZERO)
    ordered = sorted(revenue.items(), key=lambda pair: pair[1], reverse=True)
    customer_map = (
        {
            item.id: item
            for item in db.execute(select(Customer).where(Customer.id.in_([cid for cid, _ in ordered])))
            .scalars()
            .all()
        }
        if ordered
        else {}
    )
    items = []
    cumulative = ZERO
    for rank, (customer_id, amount) in enumerate(ordered, start=1):
        cumulative += amount
        customer = customer_map.get(customer_id)
        items.append(
            {
                "rank": rank,
                "customer_id": customer_id,
                "customer_name": customer.name if customer else f"客户#{customer_id}",
                "revenue": float(amount),
                "ratio": round(float(amount / total * 100), 2) if total else 0.0,
                "cumulative_ratio": round(float(cumulative / total * 100), 2) if total else 0.0,
            }
        )

    def _top_ratio(count: int) -> float:
        if not total:
            return 0.0
        return round(float(sum((amount for _, amount in ordered[:count]), ZERO) / total * 100), 2)

    top1_ratio = _top_ratio(1)
    cr5 = _top_ratio(5)
    cr10 = _top_ratio(10)
    return {
        "start": start,
        "end": end,
        "source": source,
        "total_revenue": float(total),
        "customer_count": len(ordered),
        "top_n": top_n,
        "top1_ratio": top1_ratio,
        "cr5": cr5,
        "cr10": cr10,
        "warning": bool(cr5 >= 60 or top1_ratio >= 30),
        "items": items[: max(top_n, 1)],
    }


def sales_funnel_report(
    db: Session,
    ctx: ScopeContext,
    *,
    start: str | None = None,
    end: str | None = None,
    group_by: str = "stage",
) -> dict:
    """销售漏斗：线索数、商机额、阶段/负责人转化率与平均成交周期。"""
    start, end = _month_range(start, end)
    opp_stmt = apply_scope(select(CustomerOpportunity), ctx, CustomerOpportunity, project_attr=None)
    opportunities = list(db.execute(opp_stmt).scalars().all())
    lead_stmt = apply_scope(select(CustomerLead), ctx, CustomerLead, project_attr=None)
    lead_count = len(list(db.execute(lead_stmt).scalars().all()))
    stage_order = [item.value for item in OpportunityStage]
    stage_names = dict(OPPORTUNITY_STAGE_LABELS)

    def _days(opportunity: CustomerOpportunity) -> int:
        if opportunity.created_at and opportunity.updated_at:
            return max((opportunity.updated_at - opportunity.created_at).days, 0)
        return 0

    total_amount = sum((money(item.amount_est) for item in opportunities), ZERO)
    won = [item for item in opportunities if item.stage == OpportunityStage.WON.value]
    won_amount = sum((money(item.amount_est) for item in won), ZERO)
    won_cycles = [_days(item) for item in won] if won else []
    if group_by == "owner":
        owners: dict[int | None, dict[str, Any]] = {}
        for item in opportunities:
            bucket = owners.setdefault(
                item.owner_user_id,
                {"count": 0, "amount": ZERO, "won_count": 0, "won_amount": ZERO, "cycles": []},
            )
            bucket["count"] += 1
            bucket["amount"] += money(item.amount_est)
            if item.stage == OpportunityStage.WON.value:
                bucket["won_count"] += 1
                bucket["won_amount"] += money(item.amount_est)
                bucket["cycles"].append(_days(item))
        owner_ids = [key for key in owners if key]
        users = (
            {item.id: item for item in db.execute(select(User).where(User.id.in_(owner_ids))).scalars().all()}
            if owner_ids
            else {}
        )
        items = []
        for owner_id, bucket in owners.items():
            user = users.get(owner_id) if owner_id else None
            owner_cycles = bucket["cycles"]
            items.append(
                {
                    "owner_user_id": owner_id,
                    "owner_name": user.real_name if user else ("未分配" if not owner_id else f"用户#{owner_id}"),
                    "count": bucket["count"],
                    "amount": float(bucket["amount"]),
                    "won_count": bucket["won_count"],
                    "won_amount": float(bucket["won_amount"]),
                    "conversion_rate": round(bucket["won_count"] / bucket["count"] * 100, 2)
                    if bucket["count"]
                    else 0.0,
                    "avg_cycle_days": round(sum(owner_cycles) / len(owner_cycles), 1) if owner_cycles else 0.0,
                }
            )
        items.sort(key=lambda row: row["amount"], reverse=True)
    else:
        buckets: dict[str, dict[str, Any]] = {
            stage: {"count": 0, "amount": ZERO} for stage in stage_order
        }
        for item in opportunities:
            stage = item.stage or OpportunityStage.NEW.value
            bucket = buckets.setdefault(stage, {"count": 0, "amount": ZERO})
            bucket["count"] += 1
            bucket["amount"] += money(item.amount_est)
        total_count = len(opportunities)
        items = []
        for stage in stage_order:
            bucket = buckets[stage]
            items.append(
                {
                    "stage": stage,
                    "stage_name": stage_names.get(stage, stage),
                    "count": bucket["count"],
                    "amount": float(bucket["amount"]),
                    "ratio": round(bucket["count"] / total_count * 100, 2) if total_count else 0.0,
                    "amount_ratio": round(float(bucket["amount"] / total_amount * 100), 2) if total_amount else 0.0,
                }
            )
    total_count = len(opportunities)
    return {
        "start": start,
        "end": end,
        "group_by": "owner" if group_by == "owner" else "stage",
        "lead_count": lead_count,
        "opportunity_count": total_count,
        "opportunity_amount": float(total_amount),
        "won_count": len(won),
        "won_amount": float(won_amount),
        "win_rate": round(len(won) / total_count * 100, 2) if total_count else 0.0,
        "conversion_rate": round(len(won) / lead_count * 100, 2) if lead_count else 0.0,
        "avg_cycle_days": round(sum(won_cycles) / len(won_cycles), 1) if won_cycles else 0.0,
        "items": items,
    }
