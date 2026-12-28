"""客户管理（CRM）：档案、联系人、标签、跟进、信用、交接/公海、黑名单、评价投诉、360° 视图与销售漏斗。"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from fastapi import APIRouter, Body, Depends
from sqlalchemy import select

from app.api.response import ok
from app.api.serializers import customer as serialize_customer
from app.api.serializers import to_dict
from app.core.deps import CurrentUser, DbSession, Scope, require_permission
from app.core.pagination import PageParams
from app.core.security import decrypt_text, mask_email, mask_phone
from app.models.iam import User
from app.models.platform import Customer
from app.schemas.common import (
    CustomerBlacklistIn,
    CustomerChangeIn,
    CustomerContactIn,
    CustomerFollowIn,
    CustomerHandoverIn,
    CustomerLeadIn,
    CustomerLeadUpdateIn,
    CustomerProfileIn,
    CustomerTagIn,
    OpportunityConvertIn,
    OpportunityIn,
    OpportunityUpdateIn,
)
from app.services.contract import center as contract_center
from app.services.customer import crm, pipeline
from app.utils.datetime import to_datetime

router = APIRouter(prefix="/customers", tags=["客户管理"])

VIEW = Depends(require_permission("customer:view"))
CREATE = Depends(require_permission("customer:create"))
MANAGE = Depends(require_permission("customer:manage", "customer:create"))
PLAIN = Depends(require_permission("customer:contact:view_plain"))
BLACKLIST = Depends(require_permission("customer:blacklist"))
EXPORT = Depends(require_permission("customer:export", "customer:view"))


def _names(db, user_ids: Iterable[int | None]) -> dict[int, str]:
    ids = {int(item) for item in user_ids if item}
    if not ids:
        return {}
    rows = db.execute(select(User.id, User.real_name).where(User.id.in_(ids))).all()
    return {int(uid): name for uid, name in rows}


def _customer_names(db, customer_ids: Iterable[int | None]) -> dict[int, str]:
    ids = {int(item) for item in customer_ids if item}
    if not ids:
        return {}
    rows = db.execute(select(Customer.id, Customer.name).where(Customer.id.in_(ids))).all()
    return {int(cid): name for cid, name in rows}


def _safe_decrypt(value: str | None) -> str:
    if not value:
        return ""
    try:
        return decrypt_text(value)
    except ValueError:
        return ""


def _sensitive(ctx: Scope) -> bool:
    return ctx.is_super or ctx.has_perm(crm.SENSITIVE_VIEW_PERMISSION)


def _contact_row(item, sensitive: bool) -> dict[str, Any]:
    data = to_dict(item, exclude={"phone_enc", "email_enc"})
    phone = _safe_decrypt(item.phone_enc)
    email = _safe_decrypt(item.email_enc)
    data["phone"] = phone if sensitive else mask_phone(phone)
    data["email"] = email if sensitive else mask_email(email)
    return data


def _customer_row(db, ctx: Scope, item: Customer, *, with_tags: bool = False) -> dict[str, Any]:
    data = serialize_customer(item, sensitive=_sensitive(ctx))
    data["owner_name"] = _names(db, [item.owner_user_id]).get(item.owner_user_id or 0, "")
    if with_tags:
        data["tags"] = crm.customer_tags(db, item.id)
    return data


def _lead_row(db, item) -> dict[str, Any]:
    data = to_dict(item)
    data["owner_name"] = _names(db, [item.owner_user_id]).get(item.owner_user_id or 0, "")
    data["customer_name"] = _customer_names(db, [item.customer_id]).get(item.customer_id or 0, "")
    return data


def _opportunity_row(db, item) -> dict[str, Any]:
    data = to_dict(item)
    data["owner_name"] = _names(db, [item.owner_user_id]).get(item.owner_user_id or 0, "")
    data["customer_name"] = _customer_names(db, [item.customer_id]).get(item.customer_id or 0, "")
    return data


def _handover_row(db, item) -> dict[str, Any]:
    names = _names(db, [item.from_user_id, item.to_user_id])
    data = to_dict(item)
    data["from_user_name"] = names.get(item.from_user_id or 0, "")
    data["to_user_name"] = names.get(item.to_user_id or 0, "")
    return data


# ------------------------------------------------------------------ 主档
@router.get("", summary="客户列表", dependencies=[VIEW])
def list_customers(
    db: DbSession,
    ctx: Scope,
    params: PageParams = Depends(),
    status: str | None = None,
    level: str | None = None,
    customer_type: str | None = None,
    owner_user_id: int | None = None,
    industry: str | None = None,
    tag: str | None = None,
    keyword: str | None = None,
) -> dict:
    result = crm.list_customers(
        db,
        ctx,
        params,
        status=status,
        level=level,
        customer_type=customer_type,
        owner_user_id=owner_user_id,
        industry=industry,
        tag=tag,
        keyword=keyword,
    )
    return ok(
        {
            "items": [_customer_row(db, ctx, item) for item in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
        }
    )


@router.post("", summary="新建客户（附查重提示）", dependencies=[CREATE])
def create_customer(payload: CustomerProfileIn, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    data_in = payload.model_dump(exclude_unset=True)
    similar = crm.find_duplicates(
        db,
        user.company_id,
        name=str(data_in.get("name") or ""),
        tax_no=data_in.get("tax_no"),
        phone=data_in.get("phone"),
        customer_type=str(data_in.get("type") or "ENTERPRISE"),
    )
    item = crm.create_customer(db, user, ctx, data_in)
    data = _customer_row(db, ctx, item, with_tags=True)
    data["similar_customers"] = similar
    return ok(data, "客户已创建")


@router.get("/duplicate-check", summary="客户建档查重", dependencies=[VIEW])
def duplicate_check(
    db: DbSession,
    ctx: Scope,
    name: str = "",
    tax_no: str | None = None,
    phone: str | None = None,
    customer_type: str = "ENTERPRISE",
    exclude_id: int | None = None,
) -> dict:
    return ok(
        crm.find_duplicates(
            db,
            ctx.company_id,
            name=name,
            tax_no=tax_no,
            phone=phone,
            customer_type=customer_type,
            exclude_id=exclude_id,
        )
    )


@router.get("/pool", summary="客户公海列表", dependencies=[VIEW])
def pool_customers(db: DbSession, ctx: Scope, params: PageParams = Depends(), keyword: str | None = None) -> dict:
    result = crm.pool_customers(db, ctx, params, keyword=keyword)
    return ok(
        {
            "items": [_customer_row(db, ctx, item) for item in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
        }
    )


@router.post("/pool/{customer_id}/claim", summary="公海客户认领", dependencies=[MANAGE])
def claim_customer(customer_id: int, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = crm.claim_customer(db, user, ctx, customer_id)
    return ok(_customer_row(db, ctx, item, with_tags=True), "客户已认领")


@router.get("/tags", summary="客户标签列表", dependencies=[VIEW])
def list_tags(db: DbSession, ctx: Scope) -> dict:
    return ok([to_dict(item) for item in crm.list_tags(db, ctx)])


@router.post("/tags", summary="新建客户标签", dependencies=[CREATE])
def create_tag(payload: CustomerTagIn, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = crm.create_tag(db, user, ctx, payload.model_dump())
    return ok(to_dict(item), "标签已创建")


@router.get("/export", summary="导出客户台账（写审计）", dependencies=[EXPORT])
def export_customers(
    db: DbSession,
    user: CurrentUser,
    ctx: Scope,
    status: str | None = None,
    level: str | None = None,
    tag: str | None = None,
    keyword: str | None = None,
) -> dict:
    rows = crm.export_customers(db, user, ctx, status=status, level=level, tag=tag, keyword=keyword)
    return ok({"items": [_customer_row(db, ctx, item) for item in rows], "total": len(rows)})


@router.put("/contacts/{contact_id}", summary="更新客户联系人", dependencies=[MANAGE])
def update_contact(
    contact_id: int, payload: CustomerContactIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = crm.update_contact(db, user, ctx, contact_id, payload.model_dump(exclude_unset=True))
    return ok(_contact_row(item, _sensitive(ctx)), "联系人已更新")


@router.delete("/contacts/{contact_id}", summary="停用客户联系人", dependencies=[MANAGE])
def delete_contact(contact_id: int, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = crm.delete_contact(db, user, ctx, contact_id)
    return ok(_contact_row(item, _sensitive(ctx)), "联系人已停用")


@router.get("/follows/stats", summary="跟进统计", dependencies=[VIEW])
def follow_stats(
    db: DbSession,
    ctx: Scope,
    owner_user_id: int | None = None,
    customer_id: int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    return ok(
        crm.follow_stats(
            db,
            ctx,
            owner_user_id=owner_user_id,
            customer_id=customer_id,
            date_from=to_datetime(date_from),
            date_to=to_datetime(date_to),
        )
    )


# ------------------------------------------------------------------ 线索与商机
@router.get("/leads", summary="线索列表", dependencies=[VIEW])
def list_leads(
    db: DbSession,
    ctx: Scope,
    params: PageParams = Depends(),
    stage: str | None = None,
    owner_user_id: int | None = None,
    keyword: str | None = None,
) -> dict:
    result = pipeline.list_leads(db, ctx, params, stage=stage, owner_user_id=owner_user_id, keyword=keyword)
    return ok(
        {
            "items": [_lead_row(db, item) for item in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
        }
    )


@router.post("/leads", summary="新建线索", dependencies=[CREATE])
def create_lead(payload: CustomerLeadIn, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = pipeline.create_lead(db, user, ctx, payload.model_dump(exclude_unset=True))
    return ok(_lead_row(db, item), "线索已创建")


@router.get("/leads/{lead_id}", summary="线索详情", dependencies=[VIEW])
def get_lead(lead_id: int, db: DbSession, ctx: Scope) -> dict:
    return ok(_lead_row(db, pipeline.get_lead(db, ctx, lead_id)))


@router.put("/leads/{lead_id}", summary="更新线索阶段", dependencies=[MANAGE])
def update_lead(
    lead_id: int, payload: CustomerLeadUpdateIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = pipeline.update_lead(db, user, ctx, lead_id, payload.model_dump(exclude_unset=True))
    return ok(_lead_row(db, item), "线索已更新")


@router.get("/opportunities", summary="商机列表", dependencies=[VIEW])
def list_opportunities(
    db: DbSession,
    ctx: Scope,
    params: PageParams = Depends(),
    stage: str | None = None,
    customer_id: int | None = None,
    owner_user_id: int | None = None,
    keyword: str | None = None,
) -> dict:
    result = pipeline.list_opportunities(
        db, ctx, params, stage=stage, customer_id=customer_id, owner_user_id=owner_user_id, keyword=keyword
    )
    return ok(
        {
            "items": [_opportunity_row(db, item) for item in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
        }
    )


@router.post("/opportunities", summary="新建商机", dependencies=[CREATE])
def create_opportunity(payload: OpportunityIn, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = pipeline.create_opportunity(db, user, ctx, payload.model_dump(exclude_unset=True))
    return ok(_opportunity_row(db, item), "商机已创建")


@router.get("/opportunities/{opportunity_id}", summary="商机详情", dependencies=[VIEW])
def get_opportunity(opportunity_id: int, db: DbSession, ctx: Scope) -> dict:
    return ok(_opportunity_row(db, pipeline.get_opportunity(db, ctx, opportunity_id)))


@router.put("/opportunities/{opportunity_id}", summary="更新商机阶段", dependencies=[MANAGE])
def update_opportunity(
    opportunity_id: int, payload: OpportunityUpdateIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = pipeline.update_opportunity(db, user, ctx, opportunity_id, payload.model_dump(exclude_unset=True))
    return ok(_opportunity_row(db, item), "商机已更新")


@router.get("/opportunities/{opportunity_id}/convert-brief", summary="赢单转立项预览", dependencies=[VIEW])
def convert_brief(opportunity_id: int, db: DbSession, ctx: Scope) -> dict:
    item = pipeline.get_opportunity(db, ctx, opportunity_id)
    return ok(pipeline.project_brief_for_convert(db, item))


@router.post("/opportunities/{opportunity_id}/convert", summary="赢单商机一键转立项", dependencies=[MANAGE])
def convert_opportunity(
    opportunity_id: int, payload: OpportunityConvertIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    result = pipeline.convert_opportunity(db, user, ctx, opportunity_id, payload.model_dump(exclude_unset=True))
    return ok(
        {
            "opportunity": _opportunity_row(db, result["opportunity"]),
            "project": to_dict(result["project"]),
            "initiation": to_dict(result["initiation"]),
            "credit": result["credit"],
        },
        "商机已转立项并提交审批",
    )


@router.get("/funnel", summary="销售漏斗统计", dependencies=[VIEW])
def funnel(db: DbSession, ctx: Scope) -> dict:
    return ok(pipeline.funnel_stats(db, ctx))


@router.post("/complaints/{complaint_id}/close", summary="投诉闭环", dependencies=[MANAGE])
def close_complaint(
    complaint_id: int, db: DbSession, user: CurrentUser, ctx: Scope, payload: dict[str, Any] = Body(default={})
) -> dict:
    item = crm.close_complaint(db, user, ctx, complaint_id, str((payload or {}).get("solution") or ""))
    return ok(to_dict(item), "投诉已闭环")


# ------------------------------------------------------------------ 客户详情与子资源
@router.get("/{customer_id}", summary="客户详情", dependencies=[VIEW])
def get_customer(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    item = crm.get_customer(db, ctx, customer_id)
    data = _customer_row(db, ctx, item, with_tags=True)
    sensitive = _sensitive(ctx)
    data["contacts"] = [_contact_row(row, sensitive) for row in crm.list_contacts(db, ctx, customer_id)]
    data["credit"] = crm.credit_view(db, item)
    pending = crm.pending_change(db, customer_id)
    data["pending_change_instance_id"] = pending.id if pending else None
    return ok(data)


@router.put("/{customer_id}", summary="修改客户资料（关键字段走审批）", dependencies=[MANAGE])
def update_customer(customer_id: int, payload: CustomerProfileIn, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = crm.update_customer(db, user, ctx, customer_id, payload.model_dump(exclude_unset=True))
    data = _customer_row(db, ctx, item, with_tags=True)
    pending = crm.pending_change(db, customer_id)
    data["pending_change_instance_id"] = pending.id if pending else None
    return ok(data, "客户资料已更新")


@router.post("/{customer_id}/submit-change", summary="提交客户关键资料变更审批", dependencies=[MANAGE])
def submit_change(
    customer_id: int, payload: CustomerChangeIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    instance = crm.submit_customer_change(db, user, ctx, customer_id, payload.model_dump())
    return ok({"instance_id": instance.id, "status": instance.status}, "变更审批已提交")


@router.post("/{customer_id}/deactivate", summary="停用客户（无在途合同/项目）", dependencies=[MANAGE])
def deactivate_customer(customer_id: int, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = crm.deactivate_customer(db, user, ctx, customer_id)
    return ok(_customer_row(db, ctx, item, with_tags=True), "客户已停用")


@router.post("/{customer_id}/release", summary="释放客户到公海", dependencies=[MANAGE])
def release_customer(customer_id: int, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = crm.release_customer(db, user, ctx, customer_id)
    return ok(_customer_row(db, ctx, item, with_tags=True), "客户已释放到公海")


@router.get("/{customer_id}/contacts", summary="客户联系人列表（脱敏）", dependencies=[VIEW])
def list_contacts(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    sensitive = _sensitive(ctx)
    rows = crm.list_contacts(db, ctx, customer_id)
    return ok([_contact_row(row, sensitive) for row in rows])


@router.post("/{customer_id}/contacts", summary="新增客户联系人", dependencies=[MANAGE])
def add_contact(
    customer_id: int, payload: CustomerContactIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = crm.add_contact(db, user, ctx, customer_id, payload.model_dump())
    return ok(_contact_row(item, _sensitive(ctx)), "联系人已添加")


@router.get("/{customer_id}/contacts/plain", summary="查看联系人明文（写审计）", dependencies=[PLAIN])
def view_plain_contacts(customer_id: int, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    return ok(crm.view_plain_contacts(db, user, ctx, customer_id))


@router.get("/{customer_id}/follows", summary="跟进记录", dependencies=[VIEW])
def list_follows(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    rows = crm.list_follows(db, ctx, customer_id)
    names = _names(db, [row.owner_user_id for row in rows])
    return ok([{**to_dict(row), "owner_name": names.get(row.owner_user_id or 0, "")} for row in rows])


@router.post("/{customer_id}/follows", summary="新增跟进记录", dependencies=[MANAGE])
def add_follow(
    customer_id: int, payload: CustomerFollowIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = crm.add_follow(db, user, ctx, customer_id, payload.model_dump())
    return ok(to_dict(item), "跟进记录已添加")


@router.get("/{customer_id}/credit", summary="客户信用与应收", dependencies=[VIEW])
def customer_credit(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    item = crm.get_customer(db, ctx, customer_id)
    return ok(crm.credit_view(db, item))


@router.get("/{customer_id}/contracts", summary="客户合同列表", dependencies=[VIEW])
def customer_contracts(
    customer_id: int,
    db: DbSession,
    ctx: Scope,
    params: PageParams = Depends(),
    category: str | None = None,
    status: str | None = None,
) -> dict:
    crm.get_customer(db, ctx, customer_id)
    result = contract_center.list_contracts(
        db, ctx, params, customer_id=customer_id, category=category, status=status
    )
    return ok(
        {
            "items": [to_dict(item) for item in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
        }
    )


@router.get("/{customer_id}/handovers", summary="客户交接记录", dependencies=[VIEW])
def list_handovers(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    rows = crm.list_handovers(db, ctx, customer_id)
    return ok([_handover_row(db, row) for row in rows])


@router.post("/{customer_id}/handover", summary="发起客户交接（审批）", dependencies=[MANAGE])
def start_handover(
    customer_id: int, payload: CustomerHandoverIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = crm.start_handover(db, user, ctx, customer_id, payload.model_dump())
    return ok(_handover_row(db, item), "交接审批已提交")


@router.post("/{customer_id}/blacklist", summary="申请加入黑名单（审批）", dependencies=[BLACKLIST])
def blacklist_customer(
    customer_id: int, payload: CustomerBlacklistIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    instance = crm.blacklist_customer(db, user, ctx, customer_id, payload.reason)
    return ok({"instance_id": instance.id, "status": instance.status}, "拉黑审批已提交")


@router.post("/{customer_id}/restore", summary="解除黑名单", dependencies=[BLACKLIST])
def restore_customer(customer_id: int, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = crm.restore_customer(db, user, ctx, customer_id)
    return ok(_customer_row(db, ctx, item, with_tags=True), "黑名单已解除")


@router.get("/{customer_id}/complaints", summary="投诉记录", dependencies=[VIEW])
def list_complaints(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    rows = crm.list_complaints(db, ctx, customer_id)
    names = _names(db, [row.owner_user_id for row in rows])
    return ok([{**to_dict(row), "owner_name": names.get(row.owner_user_id or 0, "")} for row in rows])


@router.post("/{customer_id}/complaints", summary="登记投诉", dependencies=[MANAGE])
def create_complaint(
    customer_id: int, db: DbSession, user: CurrentUser, ctx: Scope, payload: dict[str, Any] = Body(default={})
) -> dict:
    item = crm.create_complaint(db, user, ctx, customer_id, payload or {})
    return ok(to_dict(item), "投诉已登记")


@router.get("/{customer_id}/satisfactions", summary="满意度评价记录", dependencies=[VIEW])
def list_satisfaction(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    rows = crm.list_satisfaction(db, ctx, customer_id)
    return ok([to_dict(row) for row in rows])


@router.post("/{customer_id}/satisfactions", summary="登记满意度评价", dependencies=[MANAGE])
def create_satisfaction(
    customer_id: int, db: DbSession, user: CurrentUser, ctx: Scope, payload: dict[str, Any] = Body(default={})
) -> dict:
    item = crm.create_satisfaction(db, user, ctx, customer_id, payload or {})
    return ok(to_dict(item), "满意度评价已登记")


@router.get("/{customer_id}/overview", summary="客户 360° 视图", dependencies=[VIEW])
def customer_overview(customer_id: int, db: DbSession, ctx: Scope) -> dict:
    raw = crm.build_overview(db, ctx, customer_id)
    sensitive = _sensitive(ctx)
    return ok(
        {
            "customer": _customer_row(db, ctx, raw["customer"], with_tags=True),
            "contacts": [_contact_row(item, sensitive) for item in raw["contacts"]],
            "tags": raw["tags"],
            "follows": [to_dict(item) for item in raw["follows"]],
            "follow_stats": raw["follow_stats"],
            "credit": raw["credit"],
            "contracts": [to_dict(item) for item in raw["contracts"]],
            "projects": [to_dict(item) for item in raw["projects"]],
            "revenue_total": float(raw["revenue_total"]),
            "receipt_total": float(raw["receipt_total"]),
            "receivables": [to_dict(item) for item in raw["receivables"]],
            "complaints": [to_dict(item) for item in raw["complaints"]],
            "open_complaints": raw["open_complaints"],
            "satisfactions": [to_dict(item) for item in raw["satisfactions"]],
            "satisfaction_avg": raw["satisfaction_avg"],
            "contract_amount_total": float(raw["contract_amount_total"]),
        }
    )
