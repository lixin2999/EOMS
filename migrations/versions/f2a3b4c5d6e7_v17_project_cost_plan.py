"""v1.7 project cost plan breakdown

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-31

- 项目主档新增费用策划子项：人员工资、分包成本、办公设备、项目补助、车辆费用、项目费用
- ``budget_amount`` 作为费用策划合计（由六项子项自动汇总）
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: str | None = "e1f2a3b4c5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

COLUMNS = (
    "personnel_salary_amount",
    "subcontract_cost_amount",
    "office_equipment_amount",
    "project_subsidy_amount",
    "vehicle_expense_amount",
    "project_expense_amount",
)


def upgrade() -> None:
    for column in COLUMNS:
        op.add_column(
            "pm_project",
            sa.Column(column, sa.Numeric(precision=18, scale=2), nullable=False, server_default="0"),
        )


def downgrade() -> None:
    for column in reversed(COLUMNS):
        op.drop_column("pm_project", column)
