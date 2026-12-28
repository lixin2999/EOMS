"""v1.6 original numbers and vendor license multi-files

Revision ID: e1f2a3b4c5d6
Revises: d9e4f2a6b8c1
Create Date: 2026-12-25

- 合同主档增加原合同编号 ``original_no``
- 项目主档增加原项目编号 ``original_no``
- 供应商资质证照支持多个附件 ``file_ids_json``（保留 ``file_id`` 兼容旧数据）
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "e1f2a3b4c5d6"
down_revision: str | None = "d9e4f2a6b8c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("vd_contract", sa.Column("original_no", sa.String(length=64), nullable=True))
    op.add_column("pm_project", sa.Column("original_no", sa.String(length=64), nullable=True))
    op.add_column("vd_vendor_license", sa.Column("file_ids_json", sa.JSON(), nullable=True))
    op.create_index("ix_vd_contract_original_no", "vd_contract", ["original_no"])
    op.create_index("ix_pm_project_original_no", "pm_project", ["original_no"])


def downgrade() -> None:
    op.drop_index("ix_pm_project_original_no", table_name="pm_project")
    op.drop_index("ix_vd_contract_original_no", table_name="vd_contract")
    op.drop_column("vd_vendor_license", "file_ids_json")
    op.drop_column("pm_project", "original_no")
    op.drop_column("vd_contract", "original_no")
