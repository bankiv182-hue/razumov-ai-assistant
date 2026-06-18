"""Pydantic request/response schemas for the FastAPI dashboard.

Replaces the legacy `payload: dict = Body(...)` pattern endpoint by endpoint.
All schemas use `extra='ignore'` to remain backward-compatible with
existing clients (mobile, dashboard JS) that may send extra fields.
"""
from __future__ import annotations

from datetime import datetime
from typing import Optional, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class _Base(BaseModel):
    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)


# ─── Tasks ──────────────────────────────────────────────────────────────────

PriorityT = Literal["low", "medium", "high", "urgent"]


class TaskCreateBody(_Base):
    """POST /api/tasks — natural-language or structured creation."""
    text: Optional[str] = Field(default=None, max_length=4000)
    title: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = Field(default=None, max_length=8000)
    category: Optional[str] = Field(default=None, max_length=100)
    priority: Optional[PriorityT] = None
    deadline: Optional[datetime] = None
    assignee: Optional[str] = Field(default=None, max_length=255)
    ai_parse: Optional[bool] = False


class TaskUpdateBody(_Base):
    """PATCH /api/tasks/{id}."""
    title: Optional[str] = Field(default=None, max_length=500)
    description: Optional[str] = Field(default=None, max_length=8000)
    category: Optional[str] = Field(default=None, max_length=100)
    priority: Optional[PriorityT] = None
    deadline: Optional[datetime] = None
    assignee: Optional[str] = Field(default=None, max_length=255)
    is_done: Optional[bool] = None


# ─── Notes ──────────────────────────────────────────────────────────────────


class NoteCreateBody(_Base):
    text: Optional[str] = Field(default=None, max_length=20000)
    raw_text: Optional[str] = Field(default=None, max_length=20000)

    def get_text(self) -> str:
        return (self.text or self.raw_text or "").strip()


# ─── Habits ─────────────────────────────────────────────────────────────────


class HabitCreateBody(_Base):
    name: str = Field(..., min_length=1, max_length=255)
    description: Optional[str] = Field(default=None, max_length=2000)
    frequency: Optional[Literal["daily", "weekly"]] = "daily"


# ─── WhatsApp ───────────────────────────────────────────────────────────────


class WhatsAppContactBody(_Base):
    phone: str = Field(..., min_length=4, max_length=64)
    notes: Optional[str] = Field(default=None, max_length=1000)

    @field_validator("phone")
    @classmethod
    def _phone_digits(cls, v: str) -> str:
        v = v.strip().lstrip("+")
        if not v.replace(" ", "").isdigit():
            raise ValueError("phone must contain only digits, optional leading +")
        return v


class WhatsAppAccountBody(_Base):
    phone_number_id: str = Field(..., min_length=4, max_length=64)
    access_token: str = Field(..., min_length=10, max_length=4096)
    business_account_id: Optional[str] = Field(default=None, max_length=64)
    verify_token: Optional[str] = Field(default=None, max_length=128)
    workspace_id: Optional[int] = None


class WhatsAppSendBody(_Base):
    to: str = Field(..., min_length=4, max_length=64)
    text: str = Field(..., min_length=1, max_length=4096)


# ─── Workspaces ─────────────────────────────────────────────────────────────


class ActiveWorkspaceBody(_Base):
    workspace_id: int = Field(..., ge=1)


class WorkspacePatchBody(_Base):
    name: str = Field(..., min_length=1, max_length=255)


class InvitationCreateBody(_Base):
    role: Literal["assistant", "member", "viewer"] = "assistant"
    email: Optional[str] = Field(default=None, max_length=320)
    phone: Optional[str] = Field(default=None, max_length=64)
    telegram_id: Optional[int] = None


class MemberRoleBody(_Base):
    role: Literal["owner", "assistant", "member", "viewer"]


class InvitationAcceptBody(_Base):
    token: str = Field(..., min_length=8, max_length=128)


# ─── Sender rules ──────────────────────────────────────────────────────────


class SenderRuleBody(_Base):
    sender: str = Field(..., min_length=1, max_length=320)
    notes: Optional[str] = Field(default=None, max_length=1000)
