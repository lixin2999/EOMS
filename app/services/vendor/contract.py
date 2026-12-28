"""供应商合同兼容门面。

V1.1 起合同主档统一到 ``app.services.contract.center``，本模块保留原有函数名作为
兼容入口（旧接口 /vendors/{id}/contracts、定时任务、仪表盘风险等继续可用）。
"""

from __future__ import annotations

from app.models.enums import ContractStatus
from app.services.contract.center import (
    bind_project,
    change_status,
    contract_risks,
    create_contract,
    get_contract,
    list_contracts,
    list_vendor_projects,
    mark_expired,
    update_contract,
)

CONTRACT_STATUSES = {item.value for item in ContractStatus}

__all__ = [
    "CONTRACT_STATUSES",
    "bind_project",
    "change_status",
    "contract_risks",
    "create_contract",
    "get_contract",
    "list_contracts",
    "list_vendor_projects",
    "mark_expired",
    "update_contract",
]
