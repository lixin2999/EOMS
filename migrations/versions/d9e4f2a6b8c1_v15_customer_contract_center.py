"""v1.5 customer crm and unified contract center

Revision ID: d9e4f2a6b8c1
Revises: c8d21f4b7a53
Create Date: 2026-12-25

V1.1 增量版（版本号 V1.5）数据库迁移，对应设计文档 §5：

- M-01：扩展 ``sys_customer`` 为客户主档，并新建 CRM 子表
  （contact/tag/tag_rel/follow/lead/opportunity/credit/handover/complaint/satisfaction）。
- M-02：新建统一合同中心子表（party/project/payment_plan/attachment/change/todo），
  主档沿用物理表 ``vd_contract`` 并补齐类别/相对方/用印等字段
  （原 ``/vendors/{id}/contracts`` 接口已在应用层转发至统一合同服务，无需额外视图）。
- M-03：历史数据回填：``vd_contract`` 置为 ``PURCHASE``，按 vendor_id/project_id
  回填 ``contract_party`` / ``contract_project``。
- M-04：清理 ``pm_project.customer_id`` 无法匹配 ``sys_customer`` 的历史值（置空并输出待清洗清单）。
- M-05：新建 ``fin_receivable`` / ``fin_payable`` / ``fin_settlement``，
  ``fin_payment`` 增加 ``payable_id``、``fin_receipt`` 增加 ``advance_amount``；
  回填历史已登记收款与已付款记录（按客户/合同匹配，收款未匹配挂预收待核销池）。
- M-06：权限点/角色种子更新（客户、合同中心、应收/应付 + 5 个新角色），
  预置 ``CONTRACT`` / ``CUSTOMER_CHANGE`` / ``HANDOVER`` 流程定义，新表纳入 PostgreSQL RLS。
- M-07：``downgrade`` 逐表回滚（回填数据随表删除，清洗掉的 customer_id 不可恢复）。

空库（尚未初始化权限）升级时权限/流程种子步骤会自动跳过，由 ``scripts/create_super_admin.py`` 负责补齐。
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime

import sqlalchemy as sa
from alembic import op

revision: str = "d9e4f2a6b8c1"
down_revision: str | None = "c8d21f4b7a53"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

POLICY = """
CREATE POLICY eoms_tenant_isolation ON {table}
USING (
    current_setting('app.bypass', true) = 'on'
    OR current_setting('app.scope_all', true) = '1'
    OR company_id = nullif(current_setting('app.company_id', true), '')::int
)
"""

NEW_RLS_TABLES = [
    "customer_contact",
    "customer_tag",
    "customer_tag_rel",
    "customer_follow",
    "customer_lead",
    "customer_opportunity",
    "customer_credit",
    "customer_handover",
    "customer_complaint",
    "customer_satisfaction",
    "contract_party",
    "contract_project",
    "contract_payment_plan",
    "contract_attachment",
    "contract_change",
    "contract_todo",
    "fin_receivable",
    "fin_payable",
    "fin_settlement",
]

# ---------------------------------------------------------------- 权限与角色种子
NEW_MENUS: list[tuple[str, str, str | None, str | None, str | None, str | None, int]] = [
    ("customer:view", "客户管理", None, "/customers", "customers/Index", "UserFilled", 25),
]

NEW_APIS: list[tuple[str, str]] = [
    ("customer:create", "新建客户"),
    ("customer:manage", "客户维护"),
    ("customer:contact:view_plain", "查看联系人明文"),
    ("customer:blacklist", "客户拉黑"),
    ("customer:export", "客户导出"),
    ("contract:create", "新建合同"),
    ("contract:seal", "合同用印"),
    ("contract:change", "合同变更"),
    ("contract:export", "合同导出"),
    ("finance:receivable:manage", "应收管理"),
    ("finance:payable:manage", "应付管理"),
]

NEW_ROLE_SPECS: list[tuple[str, str, str, str]] = [
    ("SALES", "客户经理/销售", "SELF", "销售：本人客户与商机"),
    ("SALES_MANAGER", "销售主管", "DEPT_TREE", "销售主管：本部门及下级客户"),
    ("CONTRACT_ADMIN", "合同管理员", "COMPANY", "合同管理员：合同全生命周期管理"),
    ("AR_ACCOUNTANT", "应收会计", "COMPANY", "应收会计：应收与收款核销"),
    ("AP_ACCOUNTANT", "应付会计", "COMPANY", "应付会计：应付与付款核销"),
]

NEW_ROLE_PERMISSIONS: dict[str, list[str]] = {
    "SALES": [
        "dashboard",
        "menu:approval",
        "approval:expense",
        "approval:leave",
        "approval:document",
        "workflow:task",
        "workflow:instance",
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:contact:view_plain",
        "contract:view",
        "contract:create",
        "project:view",
        "report:view",
        "file:view",
        "file:upload",
    ],
    "SALES_MANAGER": [
        "dashboard",
        "menu:approval",
        "approval:expense",
        "approval:leave",
        "approval:document",
        "workflow:task",
        "workflow:instance",
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:contact:view_plain",
        "customer:blacklist",
        "customer:export",
        "contract:view",
        "contract:create",
        "contract:export",
        "project:view",
        "report:view",
        "report:export",
        "file:view",
        "file:upload",
    ],
    "CONTRACT_ADMIN": [
        "dashboard",
        "menu:approval",
        "approval:document",
        "workflow:task",
        "workflow:instance",
        "customer:view",
        "vendor:view",
        "project:view",
        "contract:view",
        "contract:create",
        "contract:manage",
        "contract:seal",
        "contract:change",
        "contract:export",
        "report:view",
        "file:view",
        "file:upload",
        "file:delete",
    ],
    "AR_ACCOUNTANT": [
        "dashboard",
        "menu:finance",
        "finance:view",
        "finance:receipt",
        "finance:revenue",
        "finance:receivable:manage",
        "customer:view",
        "contract:view",
        "report:view",
        "file:view",
        "file:upload",
    ],
    "AP_ACCOUNTANT": [
        "dashboard",
        "menu:finance",
        "finance:view",
        "finance:payment",
        "finance:cost",
        "finance:payable:manage",
        "vendor:view",
        "contract:view",
        "report:view",
        "file:view",
        "file:upload",
    ],
}

EXISTING_ROLE_GRANTS: dict[str, list[str]] = {
    "DIRECTOR": [
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:contact:view_plain",
        "customer:blacklist",
        "customer:export",
        "contract:create",
        "contract:seal",
        "contract:change",
        "contract:export",
        "finance:receivable:manage",
        "finance:payable:manage",
    ],
    "MANAGER": [
        "customer:view",
        "customer:create",
        "customer:manage",
        "customer:export",
        "contract:create",
        "contract:seal",
        "contract:change",
        "contract:export",
        "finance:receivable:manage",
        "finance:payable:manage",
    ],
    "DEPT_LEADER": [
        "customer:view",
        "customer:create",
        "customer:manage",
        "contract:create",
        "contract:export",
    ],
    "FINANCE": [
        "customer:view",
        "customer:export",
        "contract:export",
        "finance:receivable:manage",
        "finance:payable:manage",
    ],
    "PM": ["customer:view", "contract:create"],
    "PURCHASE": ["contract:create", "contract:change", "contract:export"],
    "AUDITOR": ["customer:view", "contract:export"],
}

WORKFLOW_CODES = ("CONTRACT", "CUSTOMER_CHANGE", "HANDOVER")


def _ts() -> datetime:
    return datetime.now().replace(microsecond=0)


def _scalar(conn, sql: str, **params):
    return conn.execute(sa.text(sql), params).scalar()


def _json_expr(conn, param: str) -> str:
    """PostgreSQL 的 JSON 列需要显式转换，SQLite 直接绑定字符串。"""
    return f"CAST(:{param} AS json)" if conn.dialect.name == "postgresql" else f":{param}"


# ---------------------------------------------------------------- M-01 客户 CRM
def _create_customer_tables() -> None:
    op.create_table(
        "customer_contact",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=64), nullable=True),
        sa.Column("phone_enc", sa.Text(), nullable=True),
        sa.Column("email_enc", sa.Text(), nullable=True),
        sa.Column("wechat", sa.String(length=64), nullable=True),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("remark", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_contact")),
    )
    op.create_index(op.f("ix_customer_contact_company_id"), "customer_contact", ["company_id"], unique=False)
    op.create_index("ix_customer_contact_customer", "customer_contact", ["customer_id"], unique=False)

    op.create_table(
        "customer_tag",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_tag")),
        sa.UniqueConstraint("company_id", "name", name="uq_customer_tag_company_name"),
    )
    op.create_index(op.f("ix_customer_tag_company_id"), "customer_tag", ["company_id"], unique=False)

    op.create_table(
        "customer_tag_rel",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("tag_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_tag_rel")),
        sa.UniqueConstraint("customer_id", "tag_id", name="uq_customer_tag_rel_customer_tag"),
    )
    op.create_index(op.f("ix_customer_tag_rel_company_id"), "customer_tag_rel", ["company_id"], unique=False)
    op.create_index(op.f("ix_customer_tag_rel_customer_id"), "customer_tag_rel", ["customer_id"], unique=False)
    op.create_index("ix_customer_tag_rel_tag", "customer_tag_rel", ["tag_id"], unique=False)

    op.create_table(
        "customer_follow",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("contact_id", sa.Integer(), nullable=True),
        sa.Column("way", sa.String(length=32), nullable=False),
        sa.Column("content", sa.String(length=2000), nullable=False),
        sa.Column("follow_at", sa.DateTime(), nullable=False),
        sa.Column("next_follow_at", sa.DateTime(), nullable=True),
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
        sa.Column("attachments", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_follow")),
    )
    op.create_index(op.f("ix_customer_follow_company_id"), "customer_follow", ["company_id"], unique=False)
    op.create_index("ix_customer_follow_customer_time", "customer_follow", ["customer_id", "follow_at"], unique=False)
    op.create_index("ix_customer_follow_next", "customer_follow", ["next_follow_at"], unique=False)

    op.create_table(
        "customer_lead",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("dept_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=True),
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("amount_est", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("expect_date", sa.Date(), nullable=True),
        sa.Column("lost_reason", sa.String(length=500), nullable=True),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_lead")),
    )
    op.create_index(op.f("ix_customer_lead_company_id"), "customer_lead", ["company_id"], unique=False)
    op.create_index("ix_customer_lead_owner_stage", "customer_lead", ["owner_user_id", "stage"], unique=False)

    op.create_table(
        "customer_opportunity",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("dept_id", sa.Integer(), nullable=True),
        sa.Column("lead_id", sa.Integer(), nullable=True),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("amount_est", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("win_rate", sa.Integer(), nullable=False),
        sa.Column("stage", sa.String(length=16), nullable=False),
        sa.Column("competitor", sa.String(length=255), nullable=True),
        sa.Column("bid_file_id", sa.Integer(), nullable=True),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("lost_reason", sa.String(length=500), nullable=True),
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
        sa.Column("expect_date", sa.Date(), nullable=True),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_opportunity")),
    )
    op.create_index(
        op.f("ix_customer_opportunity_company_id"), "customer_opportunity", ["company_id"], unique=False
    )
    op.create_index(
        "ix_customer_opportunity_customer_stage",
        "customer_opportunity",
        ["customer_id", "stage"],
        unique=False,
    )

    op.create_table(
        "customer_credit",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("credit_limit", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("used_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("overdue_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("overdue_days", sa.Integer(), nullable=False),
        sa.Column("risk_level", sa.String(length=16), nullable=False),
        sa.Column("updated_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_credit")),
        sa.UniqueConstraint("customer_id", name="uq_customer_credit_customer"),
    )
    op.create_index(op.f("ix_customer_credit_company_id"), "customer_credit", ["company_id"], unique=False)

    op.create_table(
        "customer_handover",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("from_user_id", sa.Integer(), nullable=True),
        sa.Column("to_user_id", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column("handover_json", sa.JSON(), nullable=False),
        sa.Column("instance_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_handover")),
    )
    op.create_index(op.f("ix_customer_handover_company_id"), "customer_handover", ["company_id"], unique=False)
    op.create_index("ix_customer_handover_customer", "customer_handover", ["customer_id"], unique=False)

    op.create_table(
        "customer_complaint",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("level", sa.String(length=16), nullable=False),
        sa.Column("content", sa.String(length=2000), nullable=False),
        sa.Column("owner_user_id", sa.Integer(), nullable=True),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("solution", sa.String(length=2000), nullable=True),
        sa.Column("closed_at", sa.DateTime(), nullable=True),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_complaint")),
    )
    op.create_index(op.f("ix_customer_complaint_company_id"), "customer_complaint", ["company_id"], unique=False)
    op.create_index(
        "ix_customer_complaint_customer_status",
        "customer_complaint",
        ["customer_id", "status"],
        unique=False,
    )

    op.create_table(
        "customer_satisfaction",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("evaluator", sa.String(length=128), nullable=True),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("comment", sa.String(length=1000), nullable=True),
        sa.Column("eval_date", sa.Date(), nullable=True),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_customer_satisfaction")),
    )
    op.create_index(
        op.f("ix_customer_satisfaction_company_id"), "customer_satisfaction", ["company_id"], unique=False
    )
    op.create_index(
        "ix_customer_satisfaction_customer", "customer_satisfaction", ["customer_id"], unique=False
    )

    with op.batch_alter_table("sys_customer", schema=None) as batch_op:
        batch_op.add_column(sa.Column("short_name", sa.String(length=128), nullable=True))
        batch_op.add_column(sa.Column("type", sa.String(length=16), nullable=False, server_default="ENTERPRISE"))
        batch_op.add_column(sa.Column("industry", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("scale", sa.String(length=32), nullable=True))
        batch_op.add_column(sa.Column("tax_no", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("reg_address", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("website", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("source", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("level", sa.String(length=16), nullable=False, server_default="B"))
        batch_op.add_column(sa.Column("owner_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("dept_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("credit_limit", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("payment_term_days", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(sa.Column("intro", sa.String(length=2000), nullable=True))
        batch_op.add_column(sa.Column("phone_hash", sa.String(length=64), nullable=True))
        batch_op.add_column(sa.Column("last_follow_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
        batch_op.create_unique_constraint("uq_sys_customer_tax_no", ["tax_no"])
        batch_op.create_index("ix_sys_customer_owner_status", ["owner_user_id", "status"], unique=False)
        batch_op.create_index(op.f("ix_sys_customer_phone_hash"), ["phone_hash"], unique=False)


# ---------------------------------------------------------------- M-02 合同中心
def _create_contract_tables() -> None:
    with op.batch_alter_table("vd_contract", schema=None) as batch_op:
        batch_op.add_column(sa.Column("category", sa.String(length=16), nullable=False, server_default="PURCHASE"))
        batch_op.add_column(sa.Column("customer_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("main_project_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("amount_excl_tax", sa.Numeric(precision=18, scale=2), nullable=True))
        batch_op.add_column(sa.Column("tax_rate", sa.Numeric(precision=8, scale=4), nullable=True))
        batch_op.add_column(sa.Column("effective_date", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("expiry_date", sa.Date(), nullable=True))
        batch_op.add_column(sa.Column("owner_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("seal_status", sa.String(length=16), nullable=False, server_default="UNSEALED"))
        batch_op.add_column(sa.Column("seal_by", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("sealed_at", sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column("instance_id", sa.Integer(), nullable=True))
        batch_op.alter_column("vendor_id", existing_type=sa.Integer(), nullable=True)
        batch_op.create_index("ix_vd_contract_customer_category", ["customer_id", "category"], unique=False)
        batch_op.create_index(op.f("ix_vd_contract_owner_user_id"), ["owner_user_id"], unique=False)

    op.create_table(
        "contract_party",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.Integer(), nullable=False),
        sa.Column("party_type", sa.String(length=16), nullable=False),
        sa.Column("party_id", sa.Integer(), nullable=True),
        sa.Column("role", sa.String(length=16), nullable=False),
        sa.Column("is_main", sa.Boolean(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("contact_snapshot_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_party")),
    )
    op.create_index(op.f("ix_contract_party_company_id"), "contract_party", ["company_id"], unique=False)
    op.create_index("ix_contract_party_contract", "contract_party", ["contract_id"], unique=False)

    op.create_table(
        "contract_project",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("is_main", sa.Boolean(), nullable=False),
        sa.Column("amount_allocated", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("remark", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_project")),
        sa.UniqueConstraint("contract_id", "project_id", name="uq_contract_project_contract_project"),
    )
    op.create_index(op.f("ix_contract_project_company_id"), "contract_project", ["company_id"], unique=False)
    op.create_index("ix_contract_project_project", "contract_project", ["project_id"], unique=False)

    op.create_table(
        "contract_payment_plan",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("ratio", sa.Numeric(precision=8, scale=4), nullable=True),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("plan_date", sa.Date(), nullable=True),
        sa.Column("milestone_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("actual_date", sa.Date(), nullable=True),
        sa.Column("settled_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_payment_plan")),
    )
    op.create_index(
        op.f("ix_contract_payment_plan_company_id"), "contract_payment_plan", ["company_id"], unique=False
    )
    op.create_index(
        "ix_contract_payment_plan_contract_seq",
        "contract_payment_plan",
        ["contract_id", "seq"],
        unique=False,
    )
    op.create_index(
        "ix_contract_payment_plan_plan_date", "contract_payment_plan", ["plan_date"], unique=False
    )

    op.create_table(
        "contract_attachment",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("file_id", sa.Integer(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_attachment")),
    )
    op.create_index(op.f("ix_contract_attachment_company_id"), "contract_attachment", ["company_id"], unique=False)
    op.create_index("ix_contract_attachment_contract", "contract_attachment", ["contract_id"], unique=False)

    op.create_table(
        "contract_change",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=16), nullable=False),
        sa.Column("before_json", sa.JSON(), nullable=False),
        sa.Column("after_json", sa.JSON(), nullable=False),
        sa.Column("reason", sa.String(length=1000), nullable=False),
        sa.Column("instance_id", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("applicant_id", sa.Integer(), nullable=True),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_change")),
    )
    op.create_index(op.f("ix_contract_change_company_id"), "contract_change", ["company_id"], unique=False)
    op.create_index("ix_contract_change_contract", "contract_change", ["contract_id"], unique=False)

    op.create_table(
        "contract_todo",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("contract_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("notified", sa.Boolean(), nullable=False),
        sa.Column("notified_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contract_todo")),
    )
    op.create_index(op.f("ix_contract_todo_company_id"), "contract_todo", ["company_id"], unique=False)
    op.create_index("ix_contract_todo_contract_type", "contract_todo", ["contract_id", "type"], unique=False)
    op.create_index("ix_contract_todo_due", "contract_todo", ["due_date", "status"], unique=False)


# ---------------------------------------------------------------- M-03 / M-04 历史数据回填
def _backfill_contract_data(conn) -> None:
    ts = _ts()
    conn.execute(sa.text("UPDATE vd_contract SET category = 'PURCHASE' WHERE category IS NULL OR category = ''"))
    party_sql = (
        "INSERT INTO contract_party "
        "(company_id, contract_id, party_type, party_id, role, is_main, name, contact_snapshot_json, created_at, updated_at) "
        "SELECT c.company_id, c.id, 'VENDOR', c.vendor_id, 'PARTY_B', :is_main, v.name, "
        + _json_expr(conn, "snapshot")
        + ", :ts, :ts "
        "FROM vd_contract c LEFT JOIN vd_vendor v ON v.id = c.vendor_id "
        "WHERE c.vendor_id IS NOT NULL AND NOT EXISTS ("
        "SELECT 1 FROM contract_party p WHERE p.contract_id = c.id AND p.party_type = 'VENDOR')"
    )
    conn.execute(sa.text(party_sql), {"is_main": True, "snapshot": "{}", "ts": ts})
    project_sql = (
        "INSERT INTO contract_project "
        "(company_id, contract_id, project_id, is_main, amount_allocated, remark, created_at, updated_at) "
        "SELECT c.company_id, c.id, c.project_id, :is_main, c.amount, :remark, :ts, :ts FROM vd_contract c "
        "WHERE c.project_id IS NOT NULL AND NOT EXISTS ("
        "SELECT 1 FROM contract_project p WHERE p.contract_id = c.id AND p.project_id = c.project_id)"
    )
    conn.execute(sa.text(project_sql), {"is_main": True, "remark": "历史合同项目回填", "ts": ts})


def _clean_project_customer(conn) -> None:
    """M-04：项目 customer_id 无法匹配客户主档时置空，并打印待清洗清单。"""
    rows = conn.execute(
        sa.text(
            "SELECT p.id, p.customer_id FROM pm_project p WHERE p.customer_id IS NOT NULL "
            "AND NOT EXISTS (SELECT 1 FROM sys_customer c WHERE c.id = p.customer_id)"
        )
    ).fetchall()
    if rows:
        for row in rows:
            project_id = row[0]
            conn.execute(
                sa.text("UPDATE pm_project SET customer_id = NULL WHERE id = :id"),
                {"id": project_id},
            )
        print(f"[migration] pm_project.customer_id 待清洗清单（已置空）: {[(row[0], row[1]) for row in rows]}")


# ---------------------------------------------------------------- M-05 应收应付与核销
def _create_finance_tables() -> None:
    op.create_table(
        "fin_receivable",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("no", sa.String(length=64), nullable=False),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("contract_id", sa.Integer(), nullable=True),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("received_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("remark", sa.String(length=1000), nullable=True),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("dept_id", sa.Integer(), nullable=True),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fin_receivable")),
        sa.UniqueConstraint("no", name="uq_fin_receivable_no"),
    )
    op.create_index(op.f("ix_fin_receivable_company_id"), "fin_receivable", ["company_id"], unique=False)
    op.create_index(op.f("ix_fin_receivable_creator_id"), "fin_receivable", ["creator_id"], unique=False)
    op.create_index(op.f("ix_fin_receivable_dept_id"), "fin_receivable", ["dept_id"], unique=False)
    op.create_index(op.f("ix_fin_receivable_project_id"), "fin_receivable", ["project_id"], unique=False)
    op.create_index("ix_fin_receivable_customer_status", "fin_receivable", ["customer_id", "status"], unique=False)
    op.create_index("ix_fin_receivable_contract", "fin_receivable", ["contract_id"], unique=False)
    op.create_index("ix_fin_receivable_due", "fin_receivable", ["due_date", "status"], unique=False)

    op.create_table(
        "fin_payable",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("no", sa.String(length=64), nullable=False),
        sa.Column("vendor_id", sa.Integer(), nullable=True),
        sa.Column("contract_id", sa.Integer(), nullable=True),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=True),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("paid_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("currency", sa.String(length=8), nullable=False),
        sa.Column("remark", sa.String(length=1000), nullable=True),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("dept_id", sa.Integer(), nullable=True),
        sa.Column("project_id", sa.Integer(), nullable=True),
        sa.Column("creator_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fin_payable")),
        sa.UniqueConstraint("no", name="uq_fin_payable_no"),
    )
    op.create_index(op.f("ix_fin_payable_company_id"), "fin_payable", ["company_id"], unique=False)
    op.create_index(op.f("ix_fin_payable_creator_id"), "fin_payable", ["creator_id"], unique=False)
    op.create_index(op.f("ix_fin_payable_dept_id"), "fin_payable", ["dept_id"], unique=False)
    op.create_index(op.f("ix_fin_payable_project_id"), "fin_payable", ["project_id"], unique=False)
    op.create_index("ix_fin_payable_vendor_status", "fin_payable", ["vendor_id", "status"], unique=False)
    op.create_index("ix_fin_payable_contract", "fin_payable", ["contract_id"], unique=False)
    op.create_index("ix_fin_payable_due", "fin_payable", ["due_date", "status"], unique=False)

    op.create_table(
        "fin_settlement",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("company_id", sa.Integer(), nullable=False),
        sa.Column("biz_type", sa.String(length=16), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("settle_date", sa.Date(), nullable=False),
        sa.Column("operator_id", sa.Integer(), nullable=True),
        sa.Column("remark", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fin_settlement")),
    )
    op.create_index(op.f("ix_fin_settlement_company_id"), "fin_settlement", ["company_id"], unique=False)
    op.create_index("ix_fin_settlement_source", "fin_settlement", ["biz_type", "source_id"], unique=False)
    op.create_index("ix_fin_settlement_target", "fin_settlement", ["biz_type", "target_id"], unique=False)

    with op.batch_alter_table("fin_payment", schema=None) as batch_op:
        batch_op.add_column(sa.Column("payable_id", sa.Integer(), nullable=True))
    with op.batch_alter_table("fin_receipt", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("advance_amount", sa.Numeric(precision=18, scale=2), nullable=False, server_default="0")
        )


def _backfill_finance(conn) -> None:
    ts = _ts()
    contracts = {
        row["id"]: {"customer_id": row["customer_id"]}
        for row in conn.execute(sa.text("SELECT id, customer_id FROM vd_contract")).mappings()
    }
    project_customers = {
        row["id"]: row["customer_id"]
        for row in conn.execute(sa.text("SELECT id, customer_id FROM pm_project WHERE customer_id IS NOT NULL")).mappings()
    }
    receipts = conn.execute(
        sa.text(
            "SELECT r.id, r.company_id, r.dept_id, r.project_id, r.customer_id, r.contract_id, "
            "r.amount, r.receipt_date, r.currency, r.creator_id FROM fin_receipt r "
            "WHERE r.status = 'REGISTERED' AND COALESCE(r.amount, 0) > 0 "
            "AND NOT EXISTS (SELECT 1 FROM fin_receivable ar "
            "WHERE ar.source_type = 'RECEIPT_BACKFILL' AND ar.source_id = r.id)"
        )
    ).mappings().all()
    for receipt in receipts:
        contract = contracts.get(receipt["contract_id"]) if receipt["contract_id"] else None
        customer_id = (
            receipt["customer_id"]
            or (contract["customer_id"] if contract else None)
            or project_customers.get(receipt["project_id"])
        )
        if customer_id is None:
            # 未匹配客户/合同：金额挂预收待核销池
            conn.execute(
                sa.text("UPDATE fin_receipt SET advance_amount = :amount WHERE id = :id"),
                {"amount": receipt["amount"], "id": receipt["id"]},
            )
            continue
        contract_id = receipt["contract_id"] if contract else None
        no = f"AR-BF-{int(receipt['id']):06d}"
        amount = receipt["amount"]
        settle_date = receipt["receipt_date"]
        conn.execute(
            sa.text(
                "INSERT INTO fin_receivable (no, customer_id, contract_id, source_type, source_id, amount, "
                "received_amount, due_date, status, currency, remark, company_id, dept_id, project_id, creator_id, "
                "created_at, updated_at, version) VALUES (:no, :customer_id, :contract_id, 'RECEIPT_BACKFILL', "
                ":source_id, :amount, :amount, :due_date, 'SETTLED', :currency, :remark, :company_id, :dept_id, "
                ":project_id, :creator_id, :ts, :ts, 1)"
            ),
            {
                "no": no,
                "customer_id": customer_id,
                "contract_id": contract_id,
                "source_id": receipt["id"],
                "amount": amount,
                "due_date": settle_date,
                "currency": receipt["currency"] or "CNY",
                "remark": "历史收款回填",
                "company_id": receipt["company_id"],
                "dept_id": receipt["dept_id"],
                "project_id": receipt["project_id"],
                "creator_id": receipt["creator_id"],
                "ts": ts,
            },
        )
        receivable_id = _scalar(conn, "SELECT id FROM fin_receivable WHERE no = :no", no=no)
        conn.execute(
            sa.text(
                "INSERT INTO fin_settlement (company_id, biz_type, source_id, target_id, amount, settle_date, "
                "operator_id, remark, created_at, updated_at) VALUES (:company_id, 'RECEIPT', :source_id, :target_id, "
                ":amount, :settle_date, :operator_id, :remark, :ts, :ts)"
            ),
            {
                "company_id": receipt["company_id"],
                "source_id": receipt["id"],
                "target_id": receivable_id,
                "amount": amount,
                "settle_date": settle_date,
                "operator_id": receipt["creator_id"],
                "remark": "历史收款回填",
                "ts": ts,
            },
        )

    payments = conn.execute(
        sa.text(
            "SELECT p.id, p.company_id, p.dept_id, p.project_id, p.vendor_id, p.contract_id, p.amount, "
            "p.pay_date, p.currency, p.creator_id FROM fin_payment p "
            "WHERE p.status = 'PAID' AND COALESCE(p.amount, 0) > 0 AND p.contract_id IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM vd_contract c WHERE c.id = p.contract_id) "
            "AND NOT EXISTS (SELECT 1 FROM fin_payable ap "
            "WHERE ap.source_type = 'PAYMENT_BACKFILL' AND ap.source_id = p.id)"
        )
    ).mappings().all()
    for payment in payments:
        no = f"AP-BF-{int(payment['id']):06d}"
        amount = payment["amount"]
        settle_date = payment["pay_date"] or ts.date()
        conn.execute(
            sa.text(
                "INSERT INTO fin_payable (no, vendor_id, contract_id, source_type, source_id, amount, paid_amount, "
                "due_date, status, currency, remark, company_id, dept_id, project_id, creator_id, created_at, "
                "updated_at, version) VALUES (:no, :vendor_id, :contract_id, 'PAYMENT_BACKFILL', :source_id, :amount, "
                ":amount, :due_date, 'SETTLED', :currency, :remark, :company_id, :dept_id, :project_id, :creator_id, "
                ":ts, :ts, 1)"
            ),
            {
                "no": no,
                "vendor_id": payment["vendor_id"],
                "contract_id": payment["contract_id"],
                "source_id": payment["id"],
                "amount": amount,
                "due_date": settle_date,
                "currency": payment["currency"] or "CNY",
                "remark": "历史付款回填",
                "company_id": payment["company_id"],
                "dept_id": payment["dept_id"],
                "project_id": payment["project_id"],
                "creator_id": payment["creator_id"],
                "ts": ts,
            },
        )
        payable_id = _scalar(conn, "SELECT id FROM fin_payable WHERE no = :no", no=no)
        conn.execute(
            sa.text(
                "INSERT INTO fin_settlement (company_id, biz_type, source_id, target_id, amount, settle_date, "
                "operator_id, remark, created_at, updated_at) VALUES (:company_id, 'PAYMENT', :source_id, :target_id, "
                ":amount, :settle_date, :operator_id, :remark, :ts, :ts)"
            ),
            {
                "company_id": payment["company_id"],
                "source_id": payment["id"],
                "target_id": payable_id,
                "amount": amount,
                "settle_date": settle_date,
                "operator_id": payment["creator_id"],
                "remark": "历史付款回填",
                "ts": ts,
            },
        )
        conn.execute(
            sa.text("UPDATE fin_payment SET payable_id = :payable_id WHERE id = :id"),
            {"payable_id": payable_id, "id": payment["id"]},
        )


# ---------------------------------------------------------------- M-06 权限 / 流程 / RLS
def _ensure_permission(conn, existing: dict[str, int], spec: dict) -> int:
    code = spec["code"]
    if code in existing:
        return existing[code]
    conn.execute(
        sa.text(
            "INSERT INTO sys_permission (code, name, type, parent_id, path, component, icon, sort, visible) "
            "VALUES (:code, :name, :type, :parent_id, :path, :component, :icon, :sort, :visible)"
        ),
        spec,
    )
    permission_id = _scalar(conn, "SELECT id FROM sys_permission WHERE code = :code", code=code)
    existing[code] = permission_id
    return permission_id


def _grant(conn, role_id: int, permission_id: int) -> None:
    exists = _scalar(
        conn,
        "SELECT id FROM sys_role_permission WHERE role_id = :role_id AND permission_id = :permission_id",
        role_id=role_id,
        permission_id=permission_id,
    )
    if exists is None:
        conn.execute(
            sa.text("INSERT INTO sys_role_permission (role_id, permission_id) VALUES (:role_id, :permission_id)"),
            {"role_id": role_id, "permission_id": permission_id},
        )


def _seed_security_data(conn) -> None:
    existing = {
        row["code"]: row["id"] for row in conn.execute(sa.text("SELECT id, code FROM sys_permission")).mappings()
    }
    if not existing:
        # 空库由 scripts/create_super_admin.py 初始化权限与角色
        return
    for code, name, parent_code, path, component, icon, sort in NEW_MENUS:
        _ensure_permission(
            conn,
            existing,
            {
                "code": code,
                "name": name,
                "type": "menu",
                "parent_id": existing.get(parent_code) if parent_code else None,
                "path": path,
                "component": component,
                "icon": icon,
                "sort": sort,
                "visible": True,
            },
        )
    for index, (code, name) in enumerate(NEW_APIS):
        _ensure_permission(
            conn,
            existing,
            {
                "code": code,
                "name": name,
                "type": "api",
                "parent_id": None,
                "path": None,
                "component": None,
                "icon": None,
                "sort": 100 + index,
                "visible": False,
            },
        )

    roles = {row["code"]: row["id"] for row in conn.execute(sa.text("SELECT id, code FROM sys_role")).mappings()}
    if not roles:
        return
    ts = _ts()
    for code, name, scope, remark in NEW_ROLE_SPECS:
        if code in roles:
            continue
        conn.execute(
            sa.text(
                "INSERT INTO sys_role (company_id, code, name, data_scope, is_builtin, status, remark, "
                "created_at, updated_at) VALUES (NULL, :code, :name, :scope, :is_builtin, 'ACTIVE', :remark, :ts, :ts)"
            ),
            {"code": code, "name": name, "scope": scope, "is_builtin": True, "remark": remark, "ts": ts},
        )
        roles[code] = _scalar(conn, "SELECT id FROM sys_role WHERE code = :code", code=code)

    all_new_codes = [item[0] for item in NEW_MENUS] + [item[0] for item in NEW_APIS]
    if "ADMIN" in roles:
        for code in all_new_codes:
            if code in existing:
                _grant(conn, roles["ADMIN"], existing[code])
    for role_code, codes in EXISTING_ROLE_GRANTS.items():
        role_id = roles.get(role_code)
        if role_id is None:
            continue
        for code in codes:
            if code in existing:
                _grant(conn, role_id, existing[code])
    for role_code, codes in NEW_ROLE_PERMISSIONS.items():
        role_id = roles.get(role_code)
        if role_id is None:
            continue
        for code in codes:
            if code in existing:
                _grant(conn, role_id, existing[code])


def _seed_workflow_definitions(conn) -> None:
    from app.workflow.definitions import DEFAULT_DEFINITIONS

    company_ids = [row[0] for row in conn.execute(sa.text("SELECT id FROM sys_company")).fetchall()]
    if not company_ids:
        return
    ts = _ts()
    json_expr = _json_expr(conn, "nodes_json")
    for company_id in company_ids:
        for code in WORKFLOW_CODES:
            exists = _scalar(
                conn,
                "SELECT id FROM wf_definition WHERE company_id = :company_id AND code = :code",
                company_id=company_id,
                code=code,
            )
            if exists is not None:
                continue
            spec = DEFAULT_DEFINITIONS[code]
            conn.execute(
                sa.text(
                    "INSERT INTO wf_definition (company_id, code, name, version, nodes_json, enabled, remark, "
                    f"created_at, updated_at) VALUES (:company_id, :code, :name, 1, {json_expr}, :enabled, "
                    ":remark, :ts, :ts)"
                ),
                {
                    "company_id": company_id,
                    "code": code,
                    "name": spec["name"],
                    "nodes_json": json.dumps(spec["nodes_json"], ensure_ascii=False),
                    "enabled": True,
                    "remark": "系统预置流程",
                    "ts": ts,
                },
            )


def _apply_rls(conn) -> None:
    if conn.dialect.name != "postgresql":
        return
    for table in NEW_RLS_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(POLICY.format(table=table))


def _revert_rls(conn) -> None:
    if conn.dialect.name != "postgresql":
        return
    for table in reversed(NEW_RLS_TABLES):
        op.execute(f"DROP POLICY IF EXISTS eoms_tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    conn = op.get_bind()
    _create_customer_tables()
    _create_contract_tables()
    _backfill_contract_data(conn)
    _clean_project_customer(conn)
    _create_finance_tables()
    _backfill_finance(conn)
    _seed_security_data(conn)
    _seed_workflow_definitions(conn)
    _apply_rls(conn)


def downgrade() -> None:
    conn = op.get_bind()
    _revert_rls(conn)

    conn.execute(
        sa.text("DELETE FROM wf_definition WHERE code IN :codes AND remark = :remark").bindparams(
            sa.bindparam("codes", expanding=True)
        ),
        {"codes": list(WORKFLOW_CODES), "remark": "系统预置流程"},
    )

    new_role_codes = [spec[0] for spec in NEW_ROLE_SPECS]
    new_perm_codes = [item[0] for item in NEW_MENUS] + [item[0] for item in NEW_APIS]
    roles = {row["code"]: row["id"] for row in conn.execute(sa.text("SELECT id, code FROM sys_role")).mappings()}
    perms = {
        row["code"]: row["id"] for row in conn.execute(sa.text("SELECT id, code FROM sys_permission")).mappings()
    }
    new_role_ids = [roles[code] for code in new_role_codes if code in roles]
    if new_role_ids:
        conn.execute(
            sa.text("DELETE FROM sys_role_permission WHERE role_id IN :role_ids").bindparams(
                sa.bindparam("role_ids", expanding=True)
            ),
            {"role_ids": new_role_ids},
        )
        conn.execute(
            sa.text("DELETE FROM sys_role WHERE id IN :role_ids").bindparams(
                sa.bindparam("role_ids", expanding=True)
            ),
            {"role_ids": new_role_ids},
        )
    new_perm_ids = [perms[code] for code in new_perm_codes if code in perms]
    if new_perm_ids:
        conn.execute(
            sa.text("DELETE FROM sys_role_permission WHERE permission_id IN :perm_ids").bindparams(
                sa.bindparam("perm_ids", expanding=True)
            ),
            {"perm_ids": new_perm_ids},
        )
        conn.execute(
            sa.text("DELETE FROM sys_permission WHERE id IN :perm_ids").bindparams(
                sa.bindparam("perm_ids", expanding=True)
            ),
            {"perm_ids": new_perm_ids},
        )

    op.drop_table("fin_settlement")
    op.drop_table("fin_payable")
    op.drop_table("fin_receivable")
    with op.batch_alter_table("fin_receipt", schema=None) as batch_op:
        batch_op.drop_column("advance_amount")
    with op.batch_alter_table("fin_payment", schema=None) as batch_op:
        batch_op.drop_column("payable_id")

    op.drop_table("contract_todo")
    op.drop_table("contract_change")
    op.drop_table("contract_attachment")
    op.drop_table("contract_payment_plan")
    op.drop_table("contract_project")
    op.drop_table("contract_party")
    with op.batch_alter_table("vd_contract", schema=None) as batch_op:
        batch_op.drop_index("ix_vd_contract_customer_category")
        batch_op.drop_index(op.f("ix_vd_contract_owner_user_id"))
        batch_op.drop_column("instance_id")
        batch_op.drop_column("sealed_at")
        batch_op.drop_column("seal_by")
        batch_op.drop_column("seal_status")
        batch_op.drop_column("owner_user_id")
        batch_op.drop_column("expiry_date")
        batch_op.drop_column("effective_date")
        batch_op.drop_column("tax_rate")
        batch_op.drop_column("amount_excl_tax")
        batch_op.drop_column("main_project_id")
        batch_op.drop_column("customer_id")
        batch_op.drop_column("category")
        # vendor_id 保持可空：统一合同中心可能存在无供应商的销售/框架合同

    op.drop_table("customer_satisfaction")
    op.drop_table("customer_complaint")
    op.drop_table("customer_handover")
    op.drop_table("customer_credit")
    op.drop_table("customer_opportunity")
    op.drop_table("customer_lead")
    op.drop_table("customer_follow")
    op.drop_table("customer_tag_rel")
    op.drop_table("customer_tag")
    op.drop_table("customer_contact")
    with op.batch_alter_table("sys_customer", schema=None) as batch_op:
        batch_op.drop_index(op.f("ix_sys_customer_phone_hash"))
        batch_op.drop_index("ix_sys_customer_owner_status")
        batch_op.drop_constraint("uq_sys_customer_tax_no", type_="unique")
        batch_op.drop_column("version")
        batch_op.drop_column("last_follow_at")
        batch_op.drop_column("phone_hash")
        batch_op.drop_column("intro")
        batch_op.drop_column("payment_term_days")
        batch_op.drop_column("credit_limit")
        batch_op.drop_column("dept_id")
        batch_op.drop_column("owner_user_id")
        batch_op.drop_column("level")
        batch_op.drop_column("source")
        batch_op.drop_column("website")
        batch_op.drop_column("reg_address")
        batch_op.drop_column("tax_no")
        batch_op.drop_column("scale")
        batch_op.drop_column("industry")
        batch_op.drop_column("type")
        batch_op.drop_column("short_name")
