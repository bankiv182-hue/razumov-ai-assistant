from datetime import datetime
from sqlalchemy import (
    Column, Integer, String, Boolean, DateTime, Text, ForeignKey, Float,
    UniqueConstraint, Index, text,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


# ─── ROLES & VISIBILITY (multi-user extension) ───────────────────────────────
ROLE_OWNER = "owner"
ROLE_ASSISTANT = "assistant"
ROLE_MEMBER = "member"
ROLE_VIEWER = "viewer"
ALL_ROLES = (ROLE_OWNER, ROLE_ASSISTANT, ROLE_MEMBER, ROLE_VIEWER)

MEMBERSHIP_ACTIVE = "active"
MEMBERSHIP_PENDING = "pending"
MEMBERSHIP_REMOVED = "removed"

INVITE_PENDING = "pending"
INVITE_ACCEPTED = "accepted"
INVITE_REVOKED = "revoked"
INVITE_EXPIRED = "expired"

# Visibility on user-generated records.
# private       → only the creator (and the workspace Owner for safety)
# workspace     → every active member of the workspace, subject to role
# role_limited  → reserved for future fine-grained access control
VIS_PRIVATE = "private"
VIS_WORKSPACE = "workspace"
VIS_ROLE_LIMITED = "role_limited"
ALL_VISIBILITIES = (VIS_PRIVATE, VIS_WORKSPACE, VIS_ROLE_LIMITED)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    telegram_id = Column(Integer, unique=True, nullable=False, index=True)
    username = Column(String(255), nullable=True)
    first_name = Column(String(255), nullable=True)
    # Optional contact fields used for invitations / multi-user platform
    email = Column(String(320), nullable=True, index=True)
    display_name = Column(String(255), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    tasks = relationship(
        "Task",
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="Task.user_id",
    )
    habits = relationship(
        "Habit",
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="Habit.user_id",
    )


# ─── WORKSPACES, MEMBERSHIP, INVITATIONS ─────────────────────────────────────


class Workspace(Base):
    """A tenant: every user gets a default workspace; assistants are invited."""
    __tablename__ = "workspaces"

    id = Column(Integer, primary_key=True)
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    slug = Column(String(64), unique=True, nullable=True, index=True)
    is_personal = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    members = relationship(
        "WorkspaceMember", back_populates="workspace", cascade="all, delete-orphan"
    )


class WorkspaceMember(Base):
    """Mapping of users to workspaces with a role and status."""
    __tablename__ = "workspace_members"

    id = Column(Integer, primary_key=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    role = Column(String(32), nullable=False, default=ROLE_MEMBER)
    status = Column(String(32), nullable=False, default=MEMBERSHIP_ACTIVE)
    invited_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    invited_at = Column(DateTime, nullable=True)
    joined_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    workspace = relationship("Workspace", back_populates="members")

    __table_args__ = (
        UniqueConstraint("workspace_id", "user_id", name="uq_member_ws_user"),
    )


class Invitation(Base):
    """Pending invitation to join a workspace with a chosen role."""
    __tablename__ = "invitations"

    id = Column(Integer, primary_key=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=False, index=True)
    invited_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # exactly one of email / phone / telegram_id will typically be set
    email = Column(String(320), nullable=True, index=True)
    phone = Column(String(64), nullable=True)
    telegram_id = Column(Integer, nullable=True, index=True)
    role = Column(String(32), nullable=False, default=ROLE_ASSISTANT)
    token = Column(String(64), unique=True, nullable=False, index=True)
    status = Column(String(32), nullable=False, default=INVITE_PENDING)
    expires_at = Column(DateTime, nullable=True)
    accepted_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    accepted_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


# ─── DOMAIN MODELS (extended with workspace_id + visibility) ────────────────


EXT_MSG_PENDING = "pending"
EXT_MSG_PROCESSING = "processing"
EXT_MSG_PROCESSED = "processed"
EXT_MSG_FAILED = "failed"


class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    # multi-tenant fields (nullable for legacy rows; backfilled by migration)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    visibility = Column(String(16), default=VIS_WORKSPACE, nullable=True)

    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    category = Column(String(100), nullable=True)
    priority = Column(String(20), default="medium")
    deadline = Column(DateTime, nullable=True)
    assignee = Column(String(255), nullable=True)
    is_done = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    completed_at = Column(DateTime, nullable=True)
    postponed_count = Column(Integer, default=0)
    reminder_sent_at = Column(DateTime, nullable=True)

    user = relationship("User", back_populates="tasks", foreign_keys=[user_id])


class Habit(Base):
    __tablename__ = "habits"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    visibility = Column(String(16), default=VIS_PRIVATE, nullable=True)

    name = Column(String(255), nullable=False)
    description = Column(Text, nullable=True)
    frequency = Column(String(50), default="daily")
    current_streak = Column(Integer, default=0)
    best_streak = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    completions = relationship("HabitCompletion", back_populates="habit", cascade="all, delete-orphan")
    user = relationship("User", back_populates="habits", foreign_keys=[user_id])


class HabitCompletion(Base):
    __tablename__ = "habit_completions"

    id = Column(Integer, primary_key=True)
    habit_id = Column(Integer, ForeignKey("habits.id"), nullable=False)
    completed_at = Column(DateTime, default=datetime.utcnow)

    habit = relationship("Habit", back_populates="completions")


class LoginToken(Base):
    __tablename__ = "login_tokens"

    id = Column(Integer, primary_key=True)
    telegram_id = Column(Integer, nullable=False, index=True)
    # Legacy plaintext column kept for backward-compat with existing live tokens
    # (≤10 min lifetime); new tokens are stored in `code_hash` only.
    code = Column(String(16), nullable=True)
    code_hash = Column(String(64), nullable=True, index=True)
    attempts = Column(Integer, default=0, nullable=True)
    expires_at = Column(DateTime, nullable=False)
    used = Column(Boolean, default=False)
    used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)


# ─── INTEGRATIONS / INBOX INTELLIGENCE ──────────────────────────────────────

PROVIDER_GMAIL = "gmail"
PROVIDER_YANDEX = "yandex"
PROVIDER_GCAL = "google_calendar"

SUGG_SUGGESTED = "suggested_by_ai"
SUGG_NEEDS_CONFIRM = "needs_confirmation"
SUGG_CREATED = "created"
SUGG_REJECTED = "rejected"

RULE_IMPORTANT = "important"
RULE_IGNORED = "ignored"
# ── Email triage extension (May 2026) ───────────────────────────────────────
# Additional sender-rule semantics. RULE_IMPORTANT/RULE_IGNORED above stay
# the canonical "always notify" / "always silent" states; the rules below
# refine routing without changing notification policy.
RULE_ALWAYS_TASK = "always_task"            # always auto-create a task
RULE_NEVER_TASK = "never_task"              # never auto-create — suggestion only
RULE_AI_HANDLE = "ai_handle"                # always route to silent AI handling
ALL_RULE_TYPES = (
    RULE_IMPORTANT, RULE_IGNORED,
    RULE_ALWAYS_TASK, RULE_NEVER_TASK, RULE_AI_HANDLE,
)

# Email triage categories on ExternalMessage.triage_category
TRIAGE_IMPORTANT_TASK = "important_task"
TRIAGE_AI_HANDLE = "ai_handle"
TRIAGE_IGNORE = "ignore_or_marketing"
ALL_TRIAGE_CATEGORIES = (TRIAGE_IMPORTANT_TASK, TRIAGE_AI_HANDLE, TRIAGE_IGNORE)


class IntegrationAccount(Base):
    """A connected external account: Gmail / Yandex / Google Calendar."""
    __tablename__ = "integration_accounts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_PRIVATE, nullable=True)

    provider = Column(String(32), nullable=False)
    account_email = Column(String(320), nullable=False)
    credentials_enc = Column(Text, nullable=False)
    status = Column(String(32), default="active")
    last_error = Column(Text, nullable=True)
    last_sync_at = Column(DateTime, nullable=True)
    cursor = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "provider", "account_email", name="uq_int_user_provider_email"),
    )


class ExternalMessage(Base):
    """Unified storage for fetched emails AND calendar events."""
    __tablename__ = "external_messages"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_PRIVATE, nullable=True)

    integration_account_id = Column(Integer, ForeignKey("integration_accounts.id"), nullable=False, index=True)
    source = Column(String(32), nullable=False)
    external_id = Column(String(255), nullable=False)
    thread_id = Column(String(255), nullable=True)
    kind = Column(String(16), nullable=False)
    sender_email = Column(String(320), nullable=True, index=True)
    sender_name = Column(String(255), nullable=True)
    subject_or_title = Column(String(1000), nullable=True)
    snippet = Column(Text, nullable=True)
    body_text = Column(Text, nullable=True)
    received_at = Column(DateTime, nullable=True)
    starts_at = Column(DateTime, nullable=True)
    ends_at = Column(DateTime, nullable=True)
    participants_json = Column(Text, nullable=True)
    labels_json = Column(Text, nullable=True)
    raw_metadata_json = Column(Text, nullable=True)
    ai_processed = Column(Boolean, default=False, index=True)
    process_status = Column(String(16), default=EXT_MSG_PENDING, nullable=True, index=True)
    process_attempts = Column(Integer, default=0, nullable=True)
    last_process_error = Column(Text, nullable=True)
    # ── Email triage (May 2026) — additive, all nullable ─────────────────
    triage_category = Column(String(32), nullable=True, index=True)   # important_task | ai_handle | ignore_or_marketing
    triage_confidence = Column(Float, nullable=True)
    triage_importance = Column(Integer, nullable=True)                # 0..100
    triage_summary = Column(Text, nullable=True)
    triage_reasoning = Column(Text, nullable=True)
    triage_action = Column(String(32), nullable=True)                 # summarize | draft_reply | archive_silently | monitor | none
    task_created_id = Column(Integer, ForeignKey("tasks.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("integration_account_id", "external_id", name="uq_ext_account_extid"),
        Index("ix_ext_user_kind", "user_id", "kind"),
    )


class AISuggestion(Base):
    """AI-extracted action waiting for the user's decision."""
    __tablename__ = "ai_suggestions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_WORKSPACE, nullable=True)

    external_message_id = Column(Integer, ForeignKey("external_messages.id"), nullable=True)
    status = Column(String(32), default=SUGG_SUGGESTED, index=True)
    suggestion_type = Column(String(32), default="task")
    source_badge = Column(String(32), nullable=True)
    title = Column(String(500), nullable=False)
    summary = Column(Text, nullable=True)
    ai_reason = Column(Text, nullable=True)
    confidence = Column(Float, default=0.0)
    payload_json = Column(Text, nullable=True)
    sender_email = Column(String(320), nullable=True, index=True)
    created_task_id = Column(Integer, ForeignKey("tasks.id"), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    confirmed_at = Column(DateTime, nullable=True)
    rejected_at = Column(DateTime, nullable=True)
    notified_at = Column(DateTime, nullable=True)


class Note(Base):
    """Free-form note with AI-structured version."""
    __tablename__ = "notes"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    # Notes default to PRIVATE — assistants must be explicitly granted access.
    visibility = Column(String(16), default=VIS_PRIVATE, nullable=True)

    raw_text = Column(Text, nullable=False)
    structured_json = Column(Text, nullable=True)
    summary = Column(String(1000), nullable=True)
    tags_csv = Column(String(500), nullable=True)
    has_action_items = Column(Boolean, default=False, index=True)
    is_important = Column(Boolean, default=False, index=True)
    embedding_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)


class WhatsAppMessage(Base):
    __tablename__ = "whatsapp_messages"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_PRIVATE, nullable=True)

    external_id = Column(String(255), nullable=False)
    sender = Column(String(255), nullable=True, index=True)
    text = Column(Text, nullable=True)
    received_at = Column(DateTime, nullable=True)
    metadata_json = Column(Text, nullable=True)
    ai_processed = Column(Boolean, default=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    # ── WhatsApp Business extension (additive, all nullable for back-compat) ──
    integration_account_id = Column(Integer, ForeignKey("integration_accounts.id"), nullable=True, index=True)
    phone_number_id = Column(String(64), nullable=True, index=True)   # Meta business number id
    sender_phone = Column(String(64), nullable=True, index=True)      # raw wa_id (E.164 digits)
    sender_name = Column(String(255), nullable=True)
    wa_message_type = Column(String(32), nullable=True)               # text/image/audio/document/interactive
    media_url = Column(Text, nullable=True)
    media_mime = Column(String(128), nullable=True)
    is_outbound = Column(Boolean, default=False, nullable=True, index=True)
    delivery_status = Column(String(32), nullable=True)               # sent/delivered/read/failed
    error_text = Column(Text, nullable=True)
    suggestion_id = Column(Integer, ForeignKey("ai_suggestions.id"), nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "external_id", name="uq_wa_user_extid"),
    )


class WhatsAppWebhookEvent(Base):
    """Raw WhatsApp webhook payload for audit + dedup.

    Meta retries failed deliveries; we use SHA256(body) as the dedup key so
    we never re-process the same payload twice even across restarts.
    """
    __tablename__ = "whatsapp_webhook_events"

    id = Column(Integer, primary_key=True)
    payload_sha256 = Column(String(64), nullable=False, unique=True, index=True)
    phone_number_id = Column(String(64), nullable=True, index=True)
    event_type = Column(String(32), nullable=True)   # "message" / "status" / "unknown"
    signature_valid = Column(Boolean, default=False, nullable=True)
    received_at = Column(DateTime, default=datetime.utcnow, index=True)
    processed = Column(Boolean, default=False, index=True)
    process_error = Column(Text, nullable=True)
    raw_json = Column(Text, nullable=False)


# ─── OPERATIONAL HQ (May 2026) ──────────────────────────────────────────────
# All tables below are NEW (created by Base.metadata.create_all).
# No ALTER on legacy tables. All FKs use string refs to avoid load-order issues.

# UnifiedInboxItem.source
INBOX_SOURCES = ("email", "gmail", "yandex", "whatsapp", "telegram", "calendar", "manual", "other")

# UnifiedInboxItem.category
INBOX_REQUIRES_ACTION = "requires_action"
INBOX_AI_HANDLE = "ai_handle"
INBOX_INFORMATION = "information"
INBOX_MARKETING = "marketing"
INBOX_NOISE = "noise"
INBOX_UNKNOWN = "unknown"
INBOX_CATEGORIES = (
    INBOX_REQUIRES_ACTION, INBOX_AI_HANDLE, INBOX_INFORMATION,
    INBOX_MARKETING, INBOX_NOISE, INBOX_UNKNOWN,
)

# UnifiedInboxItem.status
INBOX_STATUS_NEW = "new"
INBOX_STATUS_TRIAGED = "triaged"
INBOX_STATUS_ACTION_CREATED = "action_created"
INBOX_STATUS_PROCESSED = "processed"
INBOX_STATUS_IGNORED = "ignored"
INBOX_STATUS_FAILED = "failed"

# AIAction.action_type
ACTION_CREATE_TASK = "create_task"
ACTION_DRAFT_EMAIL_REPLY = "draft_email_reply"
ACTION_DRAFT_WA_REPLY = "draft_whatsapp_reply"
ACTION_SCHEDULE_MEETING = "schedule_meeting"
ACTION_SUMMARIZE_DOCUMENT = "summarize_document"
ACTION_LINK_TO_PROJECT = "link_to_project"
ACTION_CREATE_CONTACT = "create_contact"
ACTION_CREATE_DOCUMENT = "create_document"
ACTION_ASK_USER = "ask_user"
ACTION_ARCHIVE_SILENTLY = "archive_silently"
ACTION_MONITOR = "monitor"
ACTION_NONE = "none"
ALL_ACTION_TYPES = (
    ACTION_CREATE_TASK, ACTION_DRAFT_EMAIL_REPLY, ACTION_DRAFT_WA_REPLY,
    ACTION_SCHEDULE_MEETING, ACTION_SUMMARIZE_DOCUMENT, ACTION_LINK_TO_PROJECT,
    ACTION_CREATE_CONTACT, ACTION_CREATE_DOCUMENT, ACTION_ASK_USER,
    ACTION_ARCHIVE_SILENTLY, ACTION_MONITOR, ACTION_NONE,
)

# Low-risk actions that the AI may execute on its own.
LOW_RISK_ACTIONS = (
    ACTION_SUMMARIZE_DOCUMENT, ACTION_LINK_TO_PROJECT,
    ACTION_ARCHIVE_SILENTLY, ACTION_MONITOR, ACTION_NONE,
)
# High-risk actions that NEVER auto-execute (require explicit approval).
HIGH_RISK_ACTIONS = (
    ACTION_DRAFT_EMAIL_REPLY, ACTION_DRAFT_WA_REPLY, ACTION_SCHEDULE_MEETING,
)

# AIAction.status
AC_DRAFT = "draft"
AC_NEEDS_APPROVAL = "needs_approval"
AC_APPROVED = "approved"
AC_EXECUTED = "executed"
AC_REJECTED = "rejected"
AC_FAILED = "failed"
AC_CANCELLED = "cancelled"

# AIAction.risk_level
RISK_LOW = "low"
RISK_MEDIUM = "medium"
RISK_HIGH = "high"

# Project.status / priority
PROJECT_ACTIVE = "active"
PROJECT_PAUSED = "paused"
PROJECT_COMPLETED = "completed"
PROJECT_ARCHIVED = "archived"

# Document.document_type
DOC_CONTRACT = "contract"
DOC_INVOICE = "invoice"
DOC_ACT = "act"
DOC_REPORT = "report"
DOC_PRESENTATION = "presentation"
DOC_STATEMENT = "statement"
DOC_SCAN = "scan"
DOC_ARCHIVE = "archive"
DOC_OTHER = "other"
DOC_UNKNOWN = "unknown"
ALL_DOC_TYPES = (
    DOC_CONTRACT, DOC_INVOICE, DOC_ACT, DOC_REPORT, DOC_PRESENTATION,
    DOC_STATEMENT, DOC_SCAN, DOC_ARCHIVE, DOC_OTHER, DOC_UNKNOWN,
)

# Document.status
DOCSTATUS_NEW = "new"
DOCSTATUS_REVIEWED = "reviewed"
DOCSTATUS_NEEDS_ACTION = "needs_action"
DOCSTATUS_ARCHIVED = "archived"


class Project(Base):
    __tablename__ = "projects"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_WORKSPACE, nullable=True)

    name = Column(String(255), nullable=False, index=True)
    description = Column(Text, nullable=True)
    status = Column(String(32), default=PROJECT_ACTIVE, nullable=False, index=True)
    priority = Column(String(20), default="medium", nullable=False)
    tags_json = Column(Text, nullable=True)  # JSON list[str]
    aliases_json = Column(Text, nullable=True)  # JSON list[str] for keyword matching
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Contact(Base):
    __tablename__ = "contacts"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_WORKSPACE, nullable=True)

    name = Column(String(255), nullable=True)
    company = Column(String(255), nullable=True)
    email = Column(String(320), nullable=True, index=True)
    phone = Column(String(64), nullable=True, index=True)
    whatsapp_id = Column(String(64), nullable=True, index=True)
    role = Column(String(255), nullable=True)
    importance_level = Column(String(16), default="medium")  # low|medium|high|vip
    sender_type = Column(String(16), default="unknown")      # human|company|system|marketing|unknown
    is_human = Column(Boolean, default=True, nullable=True)
    default_project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    notes = Column(Text, nullable=True)
    last_interaction_at = Column(DateTime, nullable=True)
    interaction_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_WORKSPACE, nullable=True)

    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True, index=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=True)
    source = Column(String(32), nullable=False)  # email|whatsapp|telegram|manual
    source_message_id = Column(String(255), nullable=True)
    external_message_id = Column(Integer, ForeignKey("external_messages.id"), nullable=True)
    filename = Column(String(500), nullable=False)
    mime_type = Column(String(128), nullable=True)
    document_type = Column(String(32), default=DOC_UNKNOWN, nullable=False, index=True)
    title = Column(String(500), nullable=True)
    summary = Column(Text, nullable=True)
    risk_flags_json = Column(Text, nullable=True)
    amount = Column(Float, nullable=True)
    currency = Column(String(8), nullable=True)
    deadline = Column(DateTime, nullable=True)
    status = Column(String(32), default=DOCSTATUS_NEW, nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint(
            "user_id", "source", "source_message_id", "filename",
            name="uq_doc_user_source_extid_filename",
        ),
    )


class UnifiedInboxItem(Base):
    """Channel-agnostic inbox row. Mirrors ExternalMessage / WhatsAppMessage
    without replacing them — original tables remain the source of truth for
    raw payloads and channel-specific state.
    """
    __tablename__ = "unified_inbox_items"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_PRIVATE, nullable=True)

    source = Column(String(16), nullable=False, index=True)
    source_account_id = Column(Integer, nullable=True)        # IntegrationAccount.id (no FK to keep manual rows clean)
    source_message_id = Column(String(255), nullable=True, index=True)
    thread_id = Column(String(255), nullable=True)

    sender_name = Column(String(255), nullable=True)
    sender_email = Column(String(320), nullable=True, index=True)
    sender_phone = Column(String(64), nullable=True, index=True)
    sender_external_id = Column(String(255), nullable=True)
    recipient = Column(String(320), nullable=True)

    subject = Column(String(1000), nullable=True)
    body_snippet = Column(String(1000), nullable=True)
    body_text = Column(Text, nullable=True)
    received_at = Column(DateTime, nullable=True, index=True)

    has_attachments = Column(Boolean, default=False, nullable=False)
    attachment_names_json = Column(Text, nullable=True)
    attachment_mime_types_json = Column(Text, nullable=True)

    importance_score = Column(Integer, default=0, nullable=False)
    category = Column(String(32), default=INBOX_UNKNOWN, nullable=False, index=True)
    status = Column(String(32), default=INBOX_STATUS_NEW, nullable=False, index=True)

    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True, index=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=True, index=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=True)
    task_id = Column(Integer, ForeignKey("tasks.id"), nullable=True)
    ai_action_id = Column(Integer, ForeignKey("ai_actions.id"), nullable=True)
    external_message_id = Column(Integer, ForeignKey("external_messages.id"), nullable=True)
    whatsapp_message_id = Column(Integer, ForeignKey("whatsapp_messages.id"), nullable=True)

    triage_confidence = Column(Float, nullable=True)
    triage_reason_short = Column(String(500), nullable=True)

    processed_at = Column(DateTime, nullable=True)
    retry_count = Column(Integer, default=0, nullable=False)
    last_error = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint(
            "user_id", "source", "source_message_id",
            name="uq_inbox_user_source_extid",
        ),
        Index("ix_inbox_user_status", "user_id", "status"),
    )


class AIAction(Base):
    __tablename__ = "ai_actions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    visibility = Column(String(16), default=VIS_WORKSPACE, nullable=True)

    inbox_item_id = Column(Integer, ForeignKey("unified_inbox_items.id"), nullable=True, index=True)
    source = Column(String(16), nullable=True)
    action_type = Column(String(32), nullable=False, index=True)
    title = Column(String(500), nullable=False)
    description = Column(Text, nullable=True)
    proposed_payload_json = Column(Text, nullable=True)
    status = Column(String(32), default=AC_NEEDS_APPROVAL, nullable=False, index=True)
    risk_level = Column(String(8), default=RISK_MEDIUM, nullable=False)
    confidence = Column(Float, default=0.0, nullable=False)
    reason_short = Column(String(500), nullable=True)
    requires_approval = Column(Boolean, default=True, nullable=False)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=True)
    document_id = Column(Integer, ForeignKey("documents.id"), nullable=True)
    created_task_id = Column(Integer, ForeignKey("tasks.id"), nullable=True)
    executed_at = Column(DateTime, nullable=True)
    rejected_at = Column(DateTime, nullable=True)
    error = Column(String(1000), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        Index("ix_action_user_status", "user_id", "status"),
    )


# ── Dossier (people / companies / counterparties) ─────────────────────────
DOSSIER_TYPE_PERSON = "person"
DOSSIER_TYPE_COMPANY = "company"
DOSSIER_TYPE_COUNTERPARTY = "counterparty"
DOSSIER_TYPE_PROJECT_RELATED = "project_related"
DOSSIER_TYPE_UNKNOWN = "unknown"
ALL_DOSSIER_TYPES = (
    DOSSIER_TYPE_PERSON, DOSSIER_TYPE_COMPANY, DOSSIER_TYPE_COUNTERPARTY,
    DOSSIER_TYPE_PROJECT_RELATED, DOSSIER_TYPE_UNKNOWN,
)

DOSSIER_IMPORTANCE_LOW = "low"
DOSSIER_IMPORTANCE_MEDIUM = "medium"
DOSSIER_IMPORTANCE_HIGH = "high"
DOSSIER_IMPORTANCE_VIP = "vip"
ALL_DOSSIER_IMPORTANCE = (
    DOSSIER_IMPORTANCE_LOW, DOSSIER_IMPORTANCE_MEDIUM,
    DOSSIER_IMPORTANCE_HIGH, DOSSIER_IMPORTANCE_VIP,
)

# Monitoring policy. External web monitoring belongs to stage 2 — for now
# only `none` and `internal_only` are actively respected; the others are
# stored as forward-compatible labels.
MONITORING_NONE = "none"
MONITORING_INTERNAL_ONLY = "internal_only"
MONITORING_WEEKLY = "weekly"
MONITORING_DAILY = "daily"
MONITORING_DEAL_MODE = "deal_mode"
ALL_MONITORING_LEVELS = (
    MONITORING_NONE, MONITORING_INTERNAL_ONLY,
    MONITORING_WEEKLY, MONITORING_DAILY, MONITORING_DEAL_MODE,
)

DOSSIER_STATUS_ACTIVE = "active"
DOSSIER_STATUS_PAUSED = "paused"
DOSSIER_STATUS_ARCHIVED = "archived"
ALL_DOSSIER_STATUSES = (
    DOSSIER_STATUS_ACTIVE, DOSSIER_STATUS_PAUSED, DOSSIER_STATUS_ARCHIVED,
)

DOSSIER_SOURCE_TYPES = (
    "email", "whatsapp", "telegram", "calendar", "task", "note",
    "document", "news", "manual", "ai_action",
)

DOSSIER_EVENT_MESSAGE = "message"
DOSSIER_EVENT_TASK_CREATED = "task_created"
DOSSIER_EVENT_TASK_COMPLETED = "task_completed"
DOSSIER_EVENT_DOC_RECEIVED = "document_received"
DOSSIER_EVENT_DOC_REVIEWED = "document_reviewed"
DOSSIER_EVENT_MEETING = "meeting"
DOSSIER_EVENT_DEADLINE = "deadline"
DOSSIER_EVENT_PROMISE_FROM_USER = "promise_from_user"
DOSSIER_EVENT_PROMISE_TO_USER = "promise_to_user"
DOSSIER_EVENT_QUESTION_FROM_CONTACT = "question_from_contact"
DOSSIER_EVENT_QUESTION_TO_CONTACT = "question_to_contact"
DOSSIER_EVENT_NEWS_SIGNAL = "news_signal"
DOSSIER_EVENT_RISK_SIGNAL = "risk_signal"
DOSSIER_EVENT_RELATIONSHIP_NOTE = "relationship_note"
DOSSIER_EVENT_OTHER = "other"
ALL_DOSSIER_EVENT_TYPES = (
    DOSSIER_EVENT_MESSAGE, DOSSIER_EVENT_TASK_CREATED,
    DOSSIER_EVENT_TASK_COMPLETED, DOSSIER_EVENT_DOC_RECEIVED,
    DOSSIER_EVENT_DOC_REVIEWED, DOSSIER_EVENT_MEETING,
    DOSSIER_EVENT_DEADLINE, DOSSIER_EVENT_PROMISE_FROM_USER,
    DOSSIER_EVENT_PROMISE_TO_USER, DOSSIER_EVENT_QUESTION_FROM_CONTACT,
    DOSSIER_EVENT_QUESTION_TO_CONTACT, DOSSIER_EVENT_NEWS_SIGNAL,
    DOSSIER_EVENT_RISK_SIGNAL, DOSSIER_EVENT_RELATIONSHIP_NOTE,
    DOSSIER_EVENT_OTHER,
)


class ContactDossier(Base):
    """Analytical relationship layer.

    NOT a copy of every email/message — just a curated profile + AI
    summaries + links to source rows. Raw conversation lives in
    ExternalMessage / WhatsAppMessage / UnifiedInboxItem.
    """
    __tablename__ = "contact_dossiers"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)

    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=True, index=True)
    company_name = Column(String(500), nullable=True, index=True)
    person_name = Column(String(500), nullable=True, index=True)

    dossier_type = Column(String(32), default=DOSSIER_TYPE_UNKNOWN, nullable=False, index=True)
    importance_level = Column(String(16), default=DOSSIER_IMPORTANCE_MEDIUM, nullable=False, index=True)
    monitoring_level = Column(String(32), default=MONITORING_INTERNAL_ONLY, nullable=False)
    status = Column(String(16), default=DOSSIER_STATUS_ACTIVE, nullable=False, index=True)

    executive_summary = Column(Text, nullable=True)
    relationship_summary = Column(Text, nullable=True)
    open_questions_summary = Column(Text, nullable=True)
    last_interaction_summary = Column(Text, nullable=True)
    external_news_summary = Column(Text, nullable=True)
    risk_summary = Column(Text, nullable=True)
    recommended_next_action = Column(Text, nullable=True)

    last_internal_refresh_at = Column(DateTime, nullable=True)
    last_external_refresh_at = Column(DateTime, nullable=True)
    next_external_refresh_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "contact_id", name="uq_dossier_user_contact"),
        Index("ix_dossier_user_status", "user_id", "status"),
    )


class DossierEvent(Base):
    """Curated significant events (NOT a copy of every message).

    Idempotency: callers should de-dup by (dossier_id, source_type,
    source_id) at insert time. We don't add a DB UNIQUE because manual
    events legitimately have null source_id.
    """
    __tablename__ = "dossier_events"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)
    dossier_id = Column(Integer, ForeignKey("contact_dossiers.id"), nullable=False, index=True)
    contact_id = Column(Integer, ForeignKey("contacts.id"), nullable=True)
    project_id = Column(Integer, ForeignKey("projects.id"), nullable=True, index=True)

    source_type = Column(String(32), nullable=False, index=True)
    source_id = Column(Integer, nullable=True)
    event_type = Column(String(32), nullable=False, index=True)

    title = Column(String(500), nullable=False)
    summary = Column(Text, nullable=True)
    occurred_at = Column(DateTime, nullable=True, index=True)
    importance_score = Column(Integer, default=50, nullable=False)
    confidence = Column(Float, nullable=True)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, index=True)

    __table_args__ = (
        Index("ix_devent_dossier_occurred", "dossier_id", "occurred_at"),
        # Partial unique index: enforce idempotency for sourced events
        # (dossier_id + source_type + source_id) while still allowing
        # multiple manual events that legitimately have NULL source_id.
        # `sqlite_where` / `postgresql_where` keeps the constraint partial
        # on both backends we run.
        Index(
            "uq_devent_source",
            "dossier_id", "source_type", "source_id",
            unique=True,
            sqlite_where=text("source_id IS NOT NULL"),
            postgresql_where=text("source_id IS NOT NULL"),
        ),
    )


class TelegramCaptureSettings(Base):
    """Per-user settings for Telegram-as-a-source-of-input.

    Defaults: in private chat the bot still works as before (text → task),
    forwarded messages go to the unified inbox, group messages are
    captured ONLY when the bot is mentioned / replied to / addressed via
    a command. There is no MTProto / userbot involvement at any layer.
    """
    __tablename__ = "telegram_capture_settings"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, unique=True, index=True)

    capture_enabled = Column(Boolean, default=True, nullable=False)
    capture_forwarded_messages = Column(Boolean, default=True, nullable=False)
    capture_private_messages = Column(Boolean, default=True, nullable=False)
    capture_group_mentions = Column(Boolean, default=True, nullable=False)
    # JSON list of chat_ids where ALL messages should be captured (opt-in per chat).
    capture_group_all_chat_ids_json = Column(Text, nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SenderRule(Base):
    __tablename__ = "sender_rules"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    workspace_id = Column(Integer, ForeignKey("workspaces.id"), nullable=True, index=True)

    sender_email = Column(String(320), nullable=False)
    rule_type = Column(String(16), nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "sender_email", name="uq_sender_rule_user_email"),
    )
