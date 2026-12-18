"""SQLAlchemy ORM tables and Pydantic schemas for Swanvik Ops Team."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Integer, Numeric, String, Text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

AgentName = Literal["lead_router", "sales_followup", "support_replies", "weekly_reporting"]
ApprovalStatus = Literal["pending_approval", "approved", "rejected"]


class Base(DeclarativeBase):
    pass


class KBArticleRecord(Base):
    __tablename__ = "kb_articles"

    slug: Mapped[str] = mapped_column(String(64), primary_key=True)
    domain: Mapped[str] = mapped_column(String(32), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)


class ApprovalRequestRecord(Base):
    __tablename__ = "approval_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    channel_id: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_name: Mapped[str] = mapped_column(String(64), nullable=False)
    tool_args_json: Mapped[str] = mapped_column(Text, nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    decided_by: Mapped[str | None] = mapped_column(String(200), nullable=True)
    execution_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AgentTraceRecord(Base):
    __tablename__ = "agent_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    request_id: Mapped[str] = mapped_column(String(128), nullable=False)
    channel_id: Mapped[str] = mapped_column(String(64), nullable=False)
    agent_name: Mapped[str] = mapped_column(String(64), nullable=False)
    model_name: Mapped[str] = mapped_column(String(64), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(Numeric(10, 6), nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    action_taken: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class TeamMessageRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=128)
    channel_id: str = Field(default="#ops-desk", min_length=1, max_length=64)
    user_email: str = Field(default="ops-lead@swanvik.example.com", min_length=3, max_length=200)
    text: str = Field(min_length=1)


class ApprovalDecisionRequest(BaseModel):
    decision: Literal["approve", "reject"]
    decided_by: str = Field(min_length=3, max_length=200)


class SpecialistProposal(BaseModel):
    reply_text: str
    tool_name: str | None = None
    tool_args: dict[str, Any] = Field(default_factory=dict)
    input_tokens: int = 120
    output_tokens: int = 85


class TeamMessageOutcome(BaseModel):
    request_id: str
    channel_id: str
    routed_to: str
    status: Literal["completed", "pending_approval"]
    reply_text: str
    approval_id: int | None = None
    proposed_tool: str | None = None
    slack_blocks: list[dict[str, Any]] = Field(default_factory=list)


class ApprovalOutcome(BaseModel):
    approval_id: int
    request_id: str
    agent_name: str
    tool_name: str
    status: str
    decided_by: str | None
    execution_result: str | None
