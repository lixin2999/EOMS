from __future__ import annotations

from sqlalchemy import select

from app.celery_app import celery_app
from app.core.logging import get_logger
from app.db.session import session_scope
from app.models.iam import Company
from app.services.contract import center

logger = get_logger("eoms.tasks.contract")


@celery_app.task(name="eoms.contract.todo_scan")
def todo_scan(ahead_days: int = 30, plan_ahead_days: int = 7) -> dict[str, int]:
    """合同到期（提前 30 天）与付款计划到期（提前 7 天）扫描，生成待办并通知负责人与财务。"""
    companies = 0
    created = 0
    with session_scope() as db:
        rows = db.execute(select(Company).where(Company.status == "ACTIVE")).scalars().all()
        for company in rows:
            result = center.scan_contract_todos(
                db, company.id, ahead_days=ahead_days, plan_ahead_days=plan_ahead_days
            )
            created += int(result["count"])
            companies += 1
    logger.info("合同到期/付款计划扫描完成：公司=%s 新增待办=%s", companies, created)
    return {"companies": companies, "created": created}
