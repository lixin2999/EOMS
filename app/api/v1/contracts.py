"""统一合同中心：主档、相对方、付款计划、项目分摊、变更、附件与风险。

兼容旧版供应商合同接口（/vendors/{id}/contracts、/contracts/{id}/status、/contracts/{id}/payments）。
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Body, Depends, Query
from sqlalchemy import func, select

from app.api.response import ok
from app.api.serializers import file_brief, to_dict
from app.core.deps import CurrentUser, DbSession, Scope, require_permission
from app.core.pagination import PageParams
from app.models.contract import ContractParty
from app.models.finance import Payment
from app.models.iam import SysFile, User
from app.models.platform import Customer
from app.models.project import Project
from app.models.vendor import Vendor
from app.schemas.common import (
    ContractAttachmentIn,
    ContractChangeIn,
    ContractIn,
    ContractProjectIn,
    ContractSealIn,
    ContractStatusIn,
)
from app.services.contract import center
from app.services.iam.audit import write_audit

router = APIRouter(prefix="/contracts", tags=["合同管理"])

VIEW = Depends(require_permission("contract:view"))
CREATE = Depends(require_permission("contract:create", "contract:manage"))
MANAGE = Depends(require_permission("contract:manage", "contract:create"))
SEAL = Depends(require_permission("contract:seal", "contract:manage"))
CHANGE = Depends(require_permission("contract:change", "contract:manage"))
EXPORT = Depends(require_permission("contract:export", "contract:view"))


# ---------------------------------------------------------------- 序列化辅助
def _names(db, model, ids: Iterable[int | None], attr: str = "name") -> dict[int, str]:
    keys = {int(item) for item in ids if item}
    if not keys:
        return {}
    rows = db.execute(select(model.id, getattr(model, attr)).where(model.id.in_(keys))).all()
    return {int(rid): value for rid, value in rows}


def _files(db, file_ids: Iterable[int | None]) -> dict[int, dict]:
    ids = {int(item) for item in file_ids if item}
    if not ids:
        return {}
    rows = db.execute(select(SysFile).where(SysFile.id.in_(ids))).scalars().all()
    return {item.id: file_brief(item) for item in rows}


def _contract_row(db, item) -> dict:
    data = to_dict(item)
    data["vendor_name"] = _names(db, Vendor, [item.vendor_id]).get(item.vendor_id or 0, "")
    data["customer_name"] = _names(db, Customer, [item.customer_id]).get(item.customer_id or 0, "")
    project_ids = [item.project_id, item.main_project_id]
    projects = _names(db, Project, project_ids)
    data["project_name"] = projects.get(item.project_id or 0, "")
    data["main_project_name"] = projects.get(item.main_project_id or 0, "")
    data["owner_name"] = _names(db, User, [item.owner_user_id], attr="real_name").get(
        item.owner_user_id or 0, ""
    )
    return data


def _party_row(db, item) -> dict:
    data = to_dict(item)
    data["contact_snapshot"] = data.pop("contact_snapshot_json", {}) or {}
    return data


def _attachment_row(db, item) -> dict:
    data = to_dict(item)
    data["file"] = _files(db, [item.file_id]).get(item.file_id, {})
    data["uploader_name"] = _names(db, User, [item.uploaded_by], attr="real_name").get(
        item.uploaded_by or 0, ""
    )
    return data


def _change_row(db, item) -> dict:
    data = to_dict(item)
    data["applicant_name"] = _names(db, User, [item.applicant_id], attr="real_name").get(
        item.applicant_id or 0, ""
    )
    return data


def _decorate_payment_rows(db, rows: list[Payment]) -> list[dict]:
    names = _names(db, User, (row.applicant_id for row in rows), attr="real_name")
    return [{**to_dict(row), "applicant_name": names.get(row.applicant_id or 0, "")} for row in rows]


# ---------------------------------------------------------------- 列表 / 导出 / 风险
@router.get("", summary="合同列表", dependencies=[VIEW])
def list_contracts(
    db: DbSession,
    ctx: Scope,
    params: PageParams = Depends(),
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
    result = center.list_contracts(
        db,
        ctx,
        params,
        vendor_id=vendor_id,
        customer_id=customer_id,
        project_id=project_id,
        category=category,
        status=status,
        keyword=keyword,
        expiring_days=expiring_days,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
    )
    return ok(
        {
            "items": [_contract_row(db, item) for item in result["items"]],
            "total": result["total"],
            "page": result["page"],
            "page_size": result["page_size"],
        }
    )


@router.post("", summary="新建合同（草稿/直接提交/直接生效）", dependencies=[CREATE])
def create_contract(payload: ContractIn, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = center.create_contract(db, user, ctx, payload.model_dump(exclude_unset=True))
    return ok(_contract_row(db, item), "合同已创建")


@router.get("/export", summary="合同台账导出（写审计）", dependencies=[EXPORT])
def export_contracts(
    db: DbSession,
    user: CurrentUser,
    ctx: Scope,
    vendor_id: int | None = None,
    customer_id: int | None = None,
    project_id: int | None = None,
    category: str | None = None,
    status: str | None = None,
    keyword: str | None = None,
) -> dict:
    items: list[dict] = []
    page = 1
    while page <= 50:
        result = center.list_contracts(
            db,
            ctx,
            PageParams(page=page, page_size=100),
            vendor_id=vendor_id,
            customer_id=customer_id,
            project_id=project_id,
            category=category,
            status=status,
            keyword=keyword,
        )
        rows = result["items"]
        items.extend(_contract_row(db, item) for item in rows)
        if not rows or len(items) >= result["total"]:
            break
        page += 1
    write_audit(
        db,
        user=user,
        action="EXPORT_CONTRACT",
        target_type="CONTRACT",
        target_id=0,
        after={
            "count": len(items),
            "filters": {
                "vendor_id": vendor_id,
                "customer_id": customer_id,
                "project_id": project_id,
                "category": category,
                "status": status,
                "keyword": keyword,
            },
        },
    )
    return ok({"items": items, "total": len(items)})


@router.get("/risks", summary="合同到期/超付风险", dependencies=[VIEW])
def contract_risks(db: DbSession, ctx: Scope, warning_days: int = 45) -> dict:
    return ok(center.contract_risks(db, ctx, warning_days=warning_days))


# ---------------------------------------------------------------- 详情 / 更新
@router.get("/{contract_id}", summary="合同详情（相对方/计划/附件/变更史）", dependencies=[VIEW])
def get_contract(contract_id: int, db: DbSession, ctx: Scope) -> dict:
    item = center.get_contract(db, ctx, contract_id)
    data = _contract_row(db, item)
    data["file"] = _files(db, [item.file_id] if item.file_id else []).get(item.file_id or 0, {})
    parties = list(
        db.execute(
            select(ContractParty).where(ContractParty.contract_id == item.id).order_by(ContractParty.id)
        )
        .scalars()
        .all()
    )
    data["parties"] = [_party_row(db, row) for row in parties]
    plans = center.list_payment_plans(db, ctx, item.id)
    data["payment_plans"] = [to_dict(row) for row in plans]
    links = center.list_contract_projects(db, ctx, item.id)
    project_names = _names(db, Project, (row.project_id for row in links))
    allocated = sum((Decimal(str(row.amount_allocated or 0)) for row in links), Decimal("0.00"))
    data["projects"] = [
        {**to_dict(row), "project_name": project_names.get(row.project_id, "")} for row in links
    ]
    data["allocated_amount"] = float(allocated)
    data["unallocated_amount"] = float(max(Decimal(str(item.amount or 0)) - allocated, Decimal("0.00")))
    attachments = center.list_attachments(db, ctx, item.id)
    data["attachments"] = [_attachment_row(db, row) for row in attachments]
    data["changes"] = [_change_row(db, row) for row in center.list_changes(db, ctx, item.id)]
    payments = list(
        db.execute(
            select(Payment).where(Payment.contract_id == item.id).order_by(Payment.id.desc()).limit(50)
        )
        .scalars()
        .all()
    )
    data["payments"] = _decorate_payment_rows(db, payments)
    paid = db.execute(
        select(func.coalesce(func.sum(Payment.amount), 0)).where(
            Payment.contract_id == item.id, Payment.status == "PAID"
        )
    ).scalar_one()
    paid_amount = Decimal(str(paid or 0))
    contract_amount = Decimal(str(item.amount or 0))
    data["paid_amount"] = float(paid_amount)
    data["unpaid_amount"] = float(contract_amount - paid_amount)
    data["payment_ratio"] = (
        round(float(paid_amount / contract_amount * 100), 2) if contract_amount else 0.0
    )
    return ok(data)


@router.put("/{contract_id}", summary="更新合同", dependencies=[MANAGE])
def update_contract(contract_id: int, payload: ContractIn, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = center.update_contract(db, user, ctx, contract_id, payload.model_dump(exclude_unset=True))
    return ok(_contract_row(db, item), "合同已更新")


# ---------------------------------------------------------------- 审批 / 用印 / 状态
@router.post("/{contract_id}/submit", summary="提交合同审批", dependencies=[CREATE])
def submit_contract(
    contract_id: int, db: DbSession, user: CurrentUser, ctx: Scope, payload: dict[str, Any] = Body(default={})
) -> dict:
    item = center.submit_contract(db, user, ctx, contract_id, payload or {})
    return ok(_contract_row(db, item), "合同审批已提交")


@router.post("/{contract_id}/seal", summary="用印登记", dependencies=[SEAL])
def seal_contract(
    contract_id: int, payload: ContractSealIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = center.seal_contract(db, user, ctx, contract_id, payload.model_dump(exclude_unset=True))
    return ok(_contract_row(db, item), "用印已登记")


@router.post("/{contract_id}/activate", summary="激活合同（进入执行中）", dependencies=[MANAGE])
def activate_contract(contract_id: int, db: DbSession, user: CurrentUser, ctx: Scope) -> dict:
    item = center.activate_contract(db, user, ctx, contract_id)
    return ok(_contract_row(db, item), "合同已激活")


@router.post("/{contract_id}/status", summary="变更合同状态（兼容接口）", dependencies=[MANAGE])
def change_status(
    contract_id: int, payload: ContractStatusIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = center.change_status(db, user, ctx, contract_id, payload.status, payload.reason)
    return ok(_contract_row(db, item), "合同状态已更新")


# ---------------------------------------------------------------- 合同变更
@router.get("/{contract_id}/changes", summary="合同变更记录", dependencies=[VIEW])
def list_changes(contract_id: int, db: DbSession, ctx: Scope) -> dict:
    return ok([_change_row(db, row) for row in center.list_changes(db, ctx, contract_id)])


@router.post("/{contract_id}/changes", summary="发起合同变更（金额/工期/条款/终止）", dependencies=[CHANGE])
def create_change(
    contract_id: int, payload: ContractChangeIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    change = center.create_change(db, user, ctx, contract_id, payload.model_dump(exclude_unset=True))
    return ok(to_dict(change), "合同变更已提交" if payload.submit else "合同变更已生效")


# ---------------------------------------------------------------- 附件
@router.get("/{contract_id}/attachments", summary="合同附件", dependencies=[VIEW])
def list_attachments(contract_id: int, db: DbSession, ctx: Scope) -> dict:
    return ok([_attachment_row(db, row) for row in center.list_attachments(db, ctx, contract_id)])


@router.post("/{contract_id}/attachments", summary="上传合同附件", dependencies=[MANAGE])
def add_attachment(
    contract_id: int, payload: ContractAttachmentIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    item = center.add_attachment(db, user, ctx, contract_id, payload.model_dump())
    return ok(_attachment_row(db, item), "附件已上传")


# ---------------------------------------------------------------- 付款计划 / 项目分摊
@router.get("/{contract_id}/payment-plans", summary="合同付款计划", dependencies=[VIEW])
def list_payment_plans(contract_id: int, db: DbSession, ctx: Scope) -> dict:
    return ok([to_dict(row) for row in center.list_payment_plans(db, ctx, contract_id)])


@router.get("/{contract_id}/projects", summary="合同关联项目分摊", dependencies=[VIEW])
def list_contract_projects(contract_id: int, db: DbSession, ctx: Scope) -> dict:
    rows = center.list_contract_projects(db, ctx, contract_id)
    names = _names(db, Project, (row.project_id for row in rows))
    return ok([{**to_dict(row), "project_name": names.get(row.project_id, "")} for row in rows])


@router.post("/{contract_id}/projects", summary="新增合同项目分摊", dependencies=[MANAGE])
def add_contract_project(
    contract_id: int, payload: ContractProjectIn, db: DbSession, user: CurrentUser, ctx: Scope
) -> dict:
    row = center.add_contract_project(db, user, ctx, contract_id, payload.model_dump())
    names = _names(db, Project, [row.project_id])
    return ok({**to_dict(row), "project_name": names.get(row.project_id, "")}, "项目分摊已保存")


# ---------------------------------------------------------------- 付款记录（兼容）
@router.get("/{contract_id}/payments", summary="合同付款记录", dependencies=[VIEW])
def contract_payments(contract_id: int, db: DbSession, ctx: Scope) -> dict:
    item = center.get_contract(db, ctx, contract_id)
    rows = list(
        db.execute(select(Payment).where(Payment.contract_id == item.id).order_by(Payment.id.desc()))
        .scalars()
        .all()
    )
    return ok(_decorate_payment_rows(db, rows))


@router.get("/{contract_id}/todos", summary="合同待办（到期/付款计划提醒）", dependencies=[VIEW])
def contract_todos(contract_id: int, db: DbSession, ctx: Scope, limit: int = Query(100, ge=1, le=500)) -> dict:
    item = center.get_contract(db, ctx, contract_id)
    from app.models.contract import ContractTodo

    rows = list(
        db.execute(
            select(ContractTodo)
            .where(ContractTodo.contract_id == item.id)
            .order_by(ContractTodo.id.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return ok([to_dict(row) for row in rows])
