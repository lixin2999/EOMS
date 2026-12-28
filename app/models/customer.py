from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import JSON, Date, DateTime, Index, Integer, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, IdMixin, TimestampMixin, VersionMixin
from app.utils.datetime import now


class CustomerContact(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_contact"
    __table_args__ = (Index("ix_customer_contact_customer", "customer_id"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str | None] = mapped_column(String(64))
    phone_enc: Mapped[str | None] = mapped_column(Text)
    email_enc: Mapped[str | None] = mapped_column(Text)
    wechat: Mapped[str | None] = mapped_column(String(64))
    is_primary: Mapped[bool] = mapped_column(default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="ACTIVE", nullable=False)
    remark: Mapped[str | None] = mapped_column(String(500))


class CustomerTag(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_tag"
    __table_args__ = (UniqueConstraint("company_id", "name", name="uq_customer_tag_company_name"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    type: Mapped[str] = mapped_column(String(32), default="CUSTOM", nullable=False)


class CustomerTagRel(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_tag_rel"
    __table_args__ = (
        UniqueConstraint("customer_id", "tag_id", name="uq_customer_tag_rel_customer_tag"),
        Index("ix_customer_tag_rel_tag", "tag_id"),
    )

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    tag_id: Mapped[int] = mapped_column(Integer, nullable=False)


class CustomerFollow(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_follow"
    __table_args__ = (
        Index("ix_customer_follow_customer_time", "customer_id", "follow_at"),
        Index("ix_customer_follow_next", "next_follow_at"),
    )

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    contact_id: Mapped[int | None] = mapped_column(Integer)
    way: Mapped[str] = mapped_column(String(32), default="VISIT", nullable=False)
    content: Mapped[str] = mapped_column(String(2000), default="", nullable=False)
    follow_at: Mapped[datetime] = mapped_column(DateTime, default=now, nullable=False)
    next_follow_at: Mapped[datetime | None] = mapped_column(DateTime)
    owner_user_id: Mapped[int | None] = mapped_column(Integer)
    attachments: Mapped[list] = mapped_column(JSON, default=list, nullable=False)


class CustomerLead(Base, IdMixin, TimestampMixin, VersionMixin):
    __tablename__ = "customer_lead"
    __table_args__ = (Index("ix_customer_lead_owner_stage", "owner_user_id", "stage"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    dept_id: Mapped[int | None] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    customer_id: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str | None] = mapped_column(String(64))
    owner_user_id: Mapped[int | None] = mapped_column(Integer)
    stage: Mapped[str] = mapped_column(String(16), default="NEW", nullable=False)
    amount_est: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    expect_date: Mapped[date | None] = mapped_column(Date)
    lost_reason: Mapped[str | None] = mapped_column(String(500))
    creator_id: Mapped[int | None] = mapped_column(Integer)


class CustomerOpportunity(Base, IdMixin, TimestampMixin, VersionMixin):
    __tablename__ = "customer_opportunity"
    __table_args__ = (Index("ix_customer_opportunity_customer_stage", "customer_id", "stage"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    dept_id: Mapped[int | None] = mapped_column(Integer)
    lead_id: Mapped[int | None] = mapped_column(Integer)
    customer_id: Mapped[int | None] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    amount_est: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    win_rate: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    stage: Mapped[str] = mapped_column(String(16), default="NEW", nullable=False)
    competitor: Mapped[str | None] = mapped_column(String(255))
    bid_file_id: Mapped[int | None] = mapped_column(Integer)
    project_id: Mapped[int | None] = mapped_column(Integer)
    lost_reason: Mapped[str | None] = mapped_column(String(500))
    owner_user_id: Mapped[int | None] = mapped_column(Integer)
    expect_date: Mapped[date | None] = mapped_column(Date)
    creator_id: Mapped[int | None] = mapped_column(Integer)


class CustomerCredit(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_credit"
    __table_args__ = (UniqueConstraint("customer_id", name="uq_customer_credit_customer"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    credit_limit: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    used_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    overdue_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0, nullable=False)
    overdue_days: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    risk_level: Mapped[str] = mapped_column(String(16), default="LOW", nullable=False)
    updated_by: Mapped[int | None] = mapped_column(Integer)


class CustomerHandover(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_handover"
    __table_args__ = (Index("ix_customer_handover_customer", "customer_id"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    from_user_id: Mapped[int | None] = mapped_column(Integer)
    to_user_id: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500))
    handover_json: Mapped[dict] = mapped_column(JSON, default=dict, nullable=False)
    instance_id: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)
    creator_id: Mapped[int | None] = mapped_column(Integer)


class CustomerComplaint(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_complaint"
    __table_args__ = (Index("ix_customer_complaint_customer_status", "customer_id", "status"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    level: Mapped[str] = mapped_column(String(16), default="NORMAL", nullable=False)
    content: Mapped[str] = mapped_column(String(2000), default="", nullable=False)
    owner_user_id: Mapped[int | None] = mapped_column(Integer)
    due_date: Mapped[date | None] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="OPEN", nullable=False)
    solution: Mapped[str | None] = mapped_column(String(2000))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime)
    creator_id: Mapped[int | None] = mapped_column(Integer)


class CustomerSatisfaction(Base, IdMixin, TimestampMixin):
    __tablename__ = "customer_satisfaction"
    __table_args__ = (Index("ix_customer_satisfaction_customer", "customer_id"),)

    company_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    customer_id: Mapped[int] = mapped_column(Integer, nullable=False)
    project_id: Mapped[int | None] = mapped_column(Integer)
    evaluator: Mapped[str | None] = mapped_column(String(128))
    score: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    comment: Mapped[str | None] = mapped_column(String(1000))
    eval_date: Mapped[date | None] = mapped_column(Date)
    creator_id: Mapped[int | None] = mapped_column(Integer)
