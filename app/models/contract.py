from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Index, Integer, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin
from app.utils.datetime import now


class ContractParty(Base, IdMixin, TimestampMixin):
    """合同相对方（统一合同中心四层结构之一）。"""

    __tablename__ = "contract_party"
    __table_args__ = (Index("ix_contract_party_contract", "contract_id"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    contract_id: Mapped[int] = mapped_column(Integer, nullable=False)
    party_type: Mapped[str] = mapped_column(String(16), default="OTHER", nullable=False)
    party_id: Mapped[int | None] = mapped_column(Integer)
    role: Mapped[str] = mapped_column(String(16), default="PARTY_B", nullable=False)
    is_main: Mapped[bool] = mapped_column(default=True, nullable=False)
    name: Mapped[str | None] = mapped_column(String(255))
    contact_snapshot_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)


class ContractProject(Base, IdMixin, TimestampMixin):
    """合同项目分摊：amount_allocated 合计不得超过合同金额。"""

    __tablename__ = "contract_project"
    __table_args__ = (
        UniqueConstraint("contract_id", "project_id", name="uq_contract_project_contract_project"),
        Index("ix_contract_project_project", "project_id"),
    )

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    contract_id: Mapped[int] = mapped_column(Integer, nullable=False)
    project_id: Mapped[int] = mapped_column(Integer, nullable=False)
    is_main: Mapped[bool] = mapped_column(default=False, nullable=False)
    amount_allocated: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    remark: Mapped[str | None] = mapped_column(String(255))


class ContractPaymentPlan(Base, IdMixin, TimestampMixin):
    __tablename__ = "contract_payment_plan"
    __table_args__ = (
        Index("ix_contract_payment_plan_contract_seq", "contract_id", "seq"),
        Index("ix_contract_payment_plan_plan_date", "plan_date"),
    )

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    contract_id: Mapped[int] = mapped_column(Integer, nullable=False)
    seq: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    direction: Mapped[str] = mapped_column(String(16), default="PAY", nullable=False)
    ratio: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    plan_date: Mapped[date | None] = mapped_column(Date)
    milestone_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="UNPAID", nullable=False)
    actual_date: Mapped[date | None] = mapped_column(Date)
    settled_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)


class ContractAttachment(Base, IdMixin, TimestampMixin):
    __tablename__ = "contract_attachment"
    __table_args__ = (Index("ix_contract_attachment_contract", "contract_id"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    contract_id: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(32), default="正本", nullable=False)
    file_id: Mapped[int] = mapped_column(Integer, nullable=False)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    uploaded_by: Mapped[int | None] = mapped_column(Integer)


class ContractChange(Base, IdMixin, TimestampMixin):
    __tablename__ = "contract_change"
    __table_args__ = (Index("ix_contract_change_contract", "contract_id"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    contract_id: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(16), default="CLAUSE", nullable=False)
    before_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    after_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    reason: Mapped[str] = mapped_column(String(1000), default="", nullable=False)
    instance_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="APPROVED", nullable=False)
    effective_date: Mapped[date | None] = mapped_column(Date)
    applicant_id: Mapped[int | None] = mapped_column(Integer)
    version_no: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class ContractTodo(Base, IdMixin, TimestampMixin):
    __tablename__ = "contract_todo"
    __table_args__ = (
        Index("ix_contract_todo_contract_type", "contract_id", "type"),
        Index("ix_contract_todo_due", "due_date", "status"),
    )

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    contract_id: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(255), default="", nullable=False)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="OPEN", nullable=False)
    notified: Mapped[bool] = mapped_column(default=False, nullable=False)
    notified_at: Mapped[datetime | None] = mapped_column(DateTime, default=now)
