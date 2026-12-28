from __future__ import annotations

from sqlalchemy import select

from app.celery_app import celery_app
from app.core.logging import get_logger
from app.db.session import session_scope
from app.models.iam import Company
from app.services.customer.crm import DORMANT_DAYS, scan_dormant_customers

logger = get_logger("eoms.tasks.customer")


@celery_app.task(name="eoms.customer.dormant_scan")
def dormant_scan(days: int = DORMANT_DAYS) -> dict[str, int]:
    """超 N 天无跟进的活跃客户自动休眠、释放到公海并通知原负责人。"""
    companies = 0
    moved = 0
    with session_scope() as db:
        rows = db.execute(select(Company).where(Company.status == "ACTIVE")).scalars().all()
        for company in rows:
            result = scan_dormant_customers(db, company.id, days=days)
            moved += int(result["count"])
            companies += 1
    logger.info("客户休眠扫描完成：公司=%s 休眠客户=%s", companies, moved)
    return {"companies": companies, "moved": moved}
