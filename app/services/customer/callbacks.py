"""客户域审批回调：资料变更（含拉黑）、客户交接。"""

from __future__ import annotations

from app.services.customer import crm
from app.workflow.callbacks import register


@register("CUSTOMER_CHANGE", "approved")
def _customer_change_approved(db, instance):
    crm.on_customer_change_approved(db, instance)


@register("CUSTOMER_CHANGE", "rejected")
def _customer_change_rejected(db, instance):
    crm.on_customer_change_rejected(db, instance)


@register("HANDOVER", "approved")
def _handover_approved(db, instance):
    crm.on_handover_approved(db, instance)


@register("HANDOVER", "rejected")
def _handover_rejected(db, instance):
    crm.on_handover_rejected(db, instance)
