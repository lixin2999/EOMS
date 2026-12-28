"""销售漏斗：线索与商机（阶段流转、赢单转立项）。"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import Select, func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import BusinessRuleError, ConflictError, NotFoundError
from app.core.pagination import PageParams
from app.core.scope import ScopeContext, scope_condition
from app.models.customer import CustomerLead, CustomerOpportunity
from app.models.enums import CustomerStatus, OpportunityStage
from app.models.iam import User
from app.models.platform import Customer
from app.models.project import Initiation, Project
from app.services.customer import crm
from app.services.iam.audit import snapshot, write_audit
from app.utils.datetime import to_date
from app.utils.money import to_decimal

STAGES = {item.value for item in OpportunityStage}


def _lead_query(ctx: ScopeContext) -> Select:
    stmt = select(CustomerLead)
    condition = scope_condition(ctx, CustomerLead, dept_attr="dept_id", project_attr=None, creator_attr="owner_user_id")
    return stmt.where(condition) if condition is not None else stmt


def _opportunity_query(ctx: ScopeContext) -> Select:
    stmt = select(CustomerOpportunity)
    condition = scope_condition(
        ctx, CustomerOpportunity, dept_attr="dept_id", project_attr=None, creator_attr="owner_user_id"
    )
    return stmt.where(condition) if condition is not None else stmt


def _check_stage(stage: str) -> str:
    if stage not in STAGES:
        raise BusinessRuleError("阶段取值非法")
    return stage


def _check_customer(db: Session, customer_id: int | None, company_id: int) -> Customer | None:
    if not customer_id:
        return None
    customer = db.get(Customer, int(customer_id))
    if customer is None or customer.company_id != company_id:
        raise BusinessRuleError("客户不存在")
    return customer


def _activate_customer(customer: Customer | None) -> None:
    if customer is not None and customer.status == CustomerStatus.LEAD.value:
        customer.status = CustomerStatus.ACTIVE.value


# ---------------------------------------------------------------- 线索
def list_leads(
    db: Session,
    ctx: ScopeContext,
    params: PageParams,
    *,
    stage: str | None = None,
    owner_user_id: int | None = None,
    keyword: str | None = None,
) -> dict:
    stmt = _lead_query(ctx)
    if stage:
        stmt = stmt.where(CustomerLead.stage == stage)
    if owner_user_id:
        stmt = stmt.where(CustomerLead.owner_user_id == owner_user_id)
    if keyword:
        stmt = stmt.where(CustomerLead.name.like(f"%{keyword}%"))
    stmt = stmt.order_by(CustomerLead.id.desc())
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one())
    items = list(db.execute(stmt.limit(params.page_size).offset(params.offset)).scalars().all())
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


def get_lead(db: Session, ctx: ScopeContext, lead_id: int) -> CustomerLead:
    item = db.execute(_lead_query(ctx).where(CustomerLead.id == lead_id)).scalar_one_or_none()
    if item is None:
        raise NotFoundError("线索不存在或无权访问")
    return item


def create_lead(db: Session, user: User, ctx: ScopeContext, payload: dict[str, Any]) -> CustomerLead:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise BusinessRuleError("线索名称不能为空")
    stage = _check_stage(str(payload.get("stage") or OpportunityStage.NEW.value))
    customer = _check_customer(db, payload.get("customer_id"), user.company_id)
    owner = _check_owner(db, payload.get("owner_user_id") or user.id, user.company_id)
    item = CustomerLead(
        company_id=user.company_id,
        dept_id=user.dept_id,
        name=name[:255],
        customer_id=customer.id if customer else None,
        source=(payload.get("source") or "")[:64] or None,
        owner_user_id=owner.id,
        stage=stage,
        amount_est=to_decimal(payload.get("amount_est"), field_name="预计金额"),
        expect_date=to_date(payload.get("expect_date")),
        creator_id=user.id,
    )
    db.add(item)
    db.flush()
    write_audit(
        db, user=user, action="CREATE_LEAD", target_type="LEAD", target_id=item.id, after=snapshot(item)
    )
    return item


def _check_owner(db: Session, user_id: int | None, company_id: int) -> User:
    owner = db.get(User, int(user_id or 0))
    if owner is None or owner.company_id != company_id or owner.status != "ACTIVE":
        raise BusinessRuleError("负责人不存在或已停用")
    return owner


def update_lead(
    db: Session, user: User, ctx: ScopeContext, lead_id: int, payload: dict[str, Any]
) -> CustomerLead:
    item = get_lead(db, ctx, lead_id)
    expected = payload.get("version")
    if expected is not None and int(expected) != int(item.version or 1):
        raise ConflictError("线索已被修改，请刷新后重试")
    before = snapshot(item)
    if payload.get("name") is not None and str(payload["name"]).strip():
        item.name = str(payload["name"]).strip()[:255]
    if payload.get("source") is not None:
        item.source = str(payload["source"])[:64] or None
    if payload.get("customer_id") is not None:
        customer = _check_customer(db, payload.get("customer_id"), item.company_id)
        item.customer_id = customer.id if customer else None
    if payload.get("owner_user_id") is not None:
        item.owner_user_id = _check_owner(db, payload["owner_user_id"], item.company_id).id
    if payload.get("amount_est") is not None:
        item.amount_est = to_decimal(payload["amount_est"], field_name="预计金额")
    if payload.get("expect_date") is not None:
        item.expect_date = to_date(payload["expect_date"])
    if payload.get("lost_reason") is not None:
        item.lost_reason = str(payload["lost_reason"])[:500] or None
    if payload.get("stage") is not None:
        stage = _check_stage(str(payload["stage"]))
        item.stage = stage
        if stage == OpportunityStage.WON.value and item.customer_id:
            _activate_customer(db.get(Customer, item.customer_id))
    item.version = int(item.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=user,
        action="UPDATE_LEAD",
        target_type="LEAD",
        target_id=item.id,
        before=before,
        after=snapshot(item),
    )
    return item


# ---------------------------------------------------------------- 商机
def list_opportunities(
    db: Session,
    ctx: ScopeContext,
    params: PageParams,
    *,
    stage: str | None = None,
    customer_id: int | None = None,
    owner_user_id: int | None = None,
    keyword: str | None = None,
) -> dict:
    stmt = _opportunity_query(ctx)
    if stage:
        stmt = stmt.where(CustomerOpportunity.stage == stage)
    if customer_id:
        stmt = stmt.where(CustomerOpportunity.customer_id == customer_id)
    if owner_user_id:
        stmt = stmt.where(CustomerOpportunity.owner_user_id == owner_user_id)
    if keyword:
        stmt = stmt.where(or_(CustomerOpportunity.name.like(f"%{keyword}%")))
    stmt = stmt.order_by(CustomerOpportunity.id.desc())
    total = int(db.execute(select(func.count()).select_from(stmt.order_by(None).subquery())).scalar_one())
    items = list(db.execute(stmt.limit(params.page_size).offset(params.offset)).scalars().all())
    return {"items": items, "total": total, "page": params.page, "page_size": params.page_size}


def get_opportunity(db: Session, ctx: ScopeContext, opportunity_id: int) -> CustomerOpportunity:
    item = db.execute(_opportunity_query(ctx).where(CustomerOpportunity.id == opportunity_id)).scalar_one_or_none()
    if item is None:
        raise NotFoundError("商机不存在或无权访问")
    return item


def create_opportunity(db: Session, user: User, ctx: ScopeContext, payload: dict[str, Any]) -> CustomerOpportunity:
    name = str(payload.get("name") or "").strip()
    if not name:
        raise BusinessRuleError("商机名称不能为空")
    stage = _check_stage(str(payload.get("stage") or OpportunityStage.NEW.value))
    customer = _check_customer(db, payload.get("customer_id"), user.company_id)
    lead_id = payload.get("lead_id")
    if lead_id:
        lead = db.get(CustomerLead, int(lead_id))
        if lead is None or lead.company_id != user.company_id:
            raise BusinessRuleError("线索不存在")
        if customer is None and lead.customer_id:
            customer = db.get(Customer, lead.customer_id)
    owner = _check_owner(db, payload.get("owner_user_id") or user.id, user.company_id)
    item = CustomerOpportunity(
        company_id=user.company_id,
        dept_id=user.dept_id,
        lead_id=int(lead_id) if lead_id else None,
        customer_id=customer.id if customer else None,
        name=name[:255],
        amount_est=to_decimal(payload.get("amount_est"), field_name="商机金额"),
        win_rate=int(payload.get("win_rate") or 0),
        stage=stage,
        competitor=(payload.get("competitor") or "")[:255] or None,
        bid_file_id=payload.get("bid_file_id"),
        owner_user_id=owner.id,
        expect_date=to_date(payload.get("expect_date")),
        creator_id=user.id,
    )
    db.add(item)
    db.flush()
    write_audit(
        db,
        user=user,
        action="CREATE_OPPORTUNITY",
        target_type="OPPORTUNITY",
        target_id=item.id,
        after=snapshot(item),
    )
    return item


def update_opportunity(
    db: Session, user: User, ctx: ScopeContext, opportunity_id: int, payload: dict[str, Any]
) -> CustomerOpportunity:
    item = get_opportunity(db, ctx, opportunity_id)
    expected = payload.get("version")
    if expected is not None and int(expected) != int(item.version or 1):
        raise ConflictError("商机已被修改，请刷新后重试")
    before = snapshot(item)
    if payload.get("name") is not None and str(payload["name"]).strip():
        item.name = str(payload["name"]).strip()[:255]
    if payload.get("customer_id") is not None:
        customer = _check_customer(db, payload.get("customer_id"), item.company_id)
        item.customer_id = customer.id if customer else None
    if payload.get("amount_est") is not None:
        item.amount_est = to_decimal(payload["amount_est"], field_name="商机金额")
    if payload.get("win_rate") is not None:
        item.win_rate = int(payload["win_rate"])
    if payload.get("competitor") is not None:
        item.competitor = str(payload["competitor"])[:255] or None
    if payload.get("bid_file_id") is not None:
        item.bid_file_id = payload["bid_file_id"]
    if payload.get("owner_user_id") is not None:
        item.owner_user_id = _check_owner(db, payload["owner_user_id"], item.company_id).id
    if payload.get("expect_date") is not None:
        item.expect_date = to_date(payload["expect_date"])
    if payload.get("lost_reason") is not None:
        item.lost_reason = str(payload["lost_reason"])[:500] or None
    if payload.get("stage") is not None:
        stage = _check_stage(str(payload["stage"]))
        item.stage = stage
        if stage == OpportunityStage.WON.value and item.customer_id:
            _activate_customer(db.get(Customer, item.customer_id))
    item.version = int(item.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=user,
        action="UPDATE_OPPORTUNITY",
        target_type="OPPORTUNITY",
        target_id=item.id,
        before=before,
        after=snapshot(item),
    )
    return item


def convert_opportunity(
    db: Session, user: User, ctx: ScopeContext, opportunity_id: int, payload: dict[str, Any]
) -> dict[str, Any]:
    """赢单商机一键转项目立项（创建项目 + 立项申请并提交审批，校验客户信用与黑名单）。"""
    from app.services.project import project as project_service

    item = get_opportunity(db, ctx, opportunity_id)
    if item.stage != OpportunityStage.WON.value:
        raise BusinessRuleError("仅赢单商机可一键转立项")
    if item.project_id:
        raise BusinessRuleError("该商机已转立项")
    customer = _check_customer(db, item.customer_id, item.company_id)
    if customer is None:
        raise BusinessRuleError("商机未关联客户，无法转立项")
    if customer.status == CustomerStatus.BLACKLIST.value:
        raise BusinessRuleError("黑名单客户禁止立项")
    manager_id = int(payload.get("manager_id") or item.owner_user_id or user.id)
    if manager_id != user.id and not user.is_super:
        raise BusinessRuleError("只能为本人负责的项目发起立项")
    credit = crm.credit_view(db, customer)
    project_name = str(payload.get("project_name") or item.name).strip()[:255]
    contract_amount = to_decimal(
        payload.get("contract_amount") if payload.get("contract_amount") is not None else item.amount_est,
        field_name="合同金额",
    )
    budget_amount = to_decimal(payload.get("budget_amount"), field_name="预算金额")
    description = str(
        payload.get("description")
        or f"来自商机：{item.name}（客户：{customer.name}，信用等级 {customer.level}）"
    )[:2000]
    project = project_service.create_project(
        db,
        user,
        ctx,
        {
            "name": project_name,
            "type": payload.get("type") or "OTHER",
            "customer_id": customer.id,
            "manager_id": manager_id,
            "dept_id": payload.get("dept_id") or user.dept_id,
            "plan_start": payload.get("plan_start"),
            "plan_end": payload.get("plan_end"),
            "budget_amount": budget_amount,
            "contract_amount": contract_amount,
            "description": description,
        },
    )
    initiation = project_service.create_initiation(
        db,
        user,
        ctx,
        {
            "project_id": project.id,
            "background": description,
            "goal": f"商机赢单转立项：{item.name}",
            "estimate_cost": budget_amount,
            "estimate_income": contract_amount,
            "risk_desc": f"客户信用风险：{credit.get('risk_level')}，应收余额 {credit.get('receivable_balance')}",
            "submit": True,
        },
    )
    item.project_id = project.id
    item.version = int(item.version or 1) + 1
    db.flush()
    write_audit(
        db,
        user=user,
        action="CONVERT_OPPORTUNITY",
        target_type="OPPORTUNITY",
        target_id=item.id,
        after={"project_id": project.id, "project_no": project.no, "initiation_id": initiation.id},
    )
    return {"opportunity": item, "project": project, "initiation": initiation, "credit": credit}


def funnel_stats(db: Session, ctx: ScopeContext) -> dict[str, Any]:
    """销售漏斗统计：各阶段线索数/商机数与金额。"""
    lead_stmt = _lead_query(ctx)
    leads = list(db.execute(lead_stmt).scalars().all())
    opp_stmt = _opportunity_query(ctx)
    opps = list(db.execute(opp_stmt).scalars().all())
    lead_by_stage: dict[str, int] = {}
    for lead in leads:
        lead_by_stage[lead.stage] = lead_by_stage.get(lead.stage, 0) + 1
    opp_by_stage: dict[str, dict[str, Any]] = {}
    for opp in opps:
        bucket = opp_by_stage.setdefault(opp.stage, {"count": 0, "amount": Decimal("0.00")})
        bucket["count"] += 1
        bucket["amount"] += Decimal(str(opp.amount_est or 0))
    won = [opp for opp in opps if opp.stage == OpportunityStage.WON.value]
    total = len(opps)
    return {
        "lead_total": len(leads),
        "lead_by_stage": lead_by_stage,
        "opportunity_total": total,
        "opportunity_by_stage": {
            stage: {"count": value["count"], "amount": float(value["amount"])}
            for stage, value in opp_by_stage.items()
        },
        "won_count": len(won),
        "won_amount": float(sum((Decimal(str(opp.amount_est or 0)) for opp in won), Decimal("0"))),
        "win_rate": round(len(won) / total, 4) if total else 0.0,
        "avg_win_days": _avg_win_days(won),
    }


def _avg_win_days(won: list[CustomerOpportunity]) -> float:
    deltas: list[int] = []
    for opp in won:
        if opp.created_at and opp.updated_at:
            delta = (opp.updated_at.date() - opp.created_at.date()).days
            if delta >= 0:
                deltas.append(delta)
    return round(sum(deltas) / len(deltas), 2) if deltas else 0.0


def project_brief_for_convert(db: Session, opportunity: CustomerOpportunity) -> dict[str, Any]:
    """立项展示所需客户信用与历史合作信息。"""
    customer = db.get(Customer, opportunity.customer_id) if opportunity.customer_id else None
    if customer is None:
        return {}
    credit = crm.credit_view(db, customer)
    contracts = crm.customer_contracts(db, customer, limit=200)
    historical = sum((Decimal(str(item.amount or 0)) for item in contracts), Decimal("0"))
    project_count = int(
        db.execute(select(func.count(Project.id)).where(Project.customer_id == customer.id)).scalar_one()
    )
    return {
        "customer_id": customer.id,
        "customer_name": customer.name,
        "level": customer.level,
        "status": customer.status,
        "credit": credit,
        "historical_contract_amount": float(historical),
        "historical_projects": project_count,
    }


def opportunity_initiations(db: Session, opportunity: CustomerOpportunity) -> list[Initiation]:
    if not opportunity.project_id:
        return []
    return list(
        db.execute(select(Initiation).where(Initiation.project_id == opportunity.project_id)).scalars().all()
    )
