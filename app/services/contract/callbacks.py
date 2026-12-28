"""合同域审批回调：合同审批、合同变更审批。"""

from __future__ import annotations

from app.services.contract import center
from app.workflow.callbacks import register


@register("CONTRACT", "approved")
def _contract_approved(db, instance):
    center.on_contract_approved(db, instance)


@register("CONTRACT", "rejected")
def _contract_rejected(db, instance):
    center.on_contract_rejected(db, instance)
