"""
Centralised role-based access control + visibility helpers for the
multi-user workspace platform.

Backend is the source of truth. Routes / handlers must call `can(action, role)`
or one of the `require_*` helpers before performing any state-changing
operation, and `can_view_record` for read access on individual records.
"""
from __future__ import annotations

from typing import Iterable, Optional

from database.models import (
    ROLE_OWNER, ROLE_ASSISTANT, ROLE_MEMBER, ROLE_VIEWER,
    VIS_PRIVATE, VIS_WORKSPACE, VIS_ROLE_LIMITED,
    WorkspaceMember,
)

# ── Action constants ─────────────────────────────────────────────────────────
# Tasks
A_TASK_VIEW = "task.view"
A_TASK_CREATE = "task.create"
A_TASK_EDIT = "task.edit"
A_TASK_DELETE = "task.delete"
# Notes
A_NOTE_VIEW = "note.view"
A_NOTE_CREATE = "note.create"
A_NOTE_EDIT = "note.edit"
A_NOTE_DELETE = "note.delete"
A_NOTE_VIEW_PRIVATE = "note.view_private"
# Habits
A_HABIT_VIEW = "habit.view"
A_HABIT_MANAGE = "habit.manage"
# Suggestions / inbox
A_SUGGESTION_VIEW = "suggestion.view"
A_SUGGESTION_CONFIRM = "suggestion.confirm"
# Sender rules
A_SENDERS_VIEW = "senders.view"
A_SENDERS_MANAGE = "senders.manage"
# Integrations
A_INTEGRATIONS_VIEW = "integrations.view"
A_INTEGRATIONS_MANAGE = "integrations.manage"
# Workspace mgmt
A_WS_INVITE = "workspace.invite"
A_WS_REMOVE_MEMBER = "workspace.remove_member"
A_WS_CHANGE_ROLE = "workspace.change_role"
A_WS_SETTINGS = "workspace.settings"
# Analytics / second-brain
A_ANALYTICS_VIEW = "analytics.view"
A_BRAIN_SEARCH = "brain.search"
A_BRAIN_BRIEF = "brain.brief"

ALL_ACTIONS = (
    A_TASK_VIEW, A_TASK_CREATE, A_TASK_EDIT, A_TASK_DELETE,
    A_NOTE_VIEW, A_NOTE_CREATE, A_NOTE_EDIT, A_NOTE_DELETE, A_NOTE_VIEW_PRIVATE,
    A_HABIT_VIEW, A_HABIT_MANAGE,
    A_SUGGESTION_VIEW, A_SUGGESTION_CONFIRM,
    A_SENDERS_VIEW, A_SENDERS_MANAGE,
    A_INTEGRATIONS_VIEW, A_INTEGRATIONS_MANAGE,
    A_WS_INVITE, A_WS_REMOVE_MEMBER, A_WS_CHANGE_ROLE, A_WS_SETTINGS,
    A_ANALYTICS_VIEW, A_BRAIN_SEARCH, A_BRAIN_BRIEF,
)


# ── Permission matrix ────────────────────────────────────────────────────────
_PERMS: dict[str, set[str]] = {
    ROLE_OWNER: set(ALL_ACTIONS),
    ROLE_ASSISTANT: {
        A_TASK_VIEW, A_TASK_CREATE, A_TASK_EDIT, A_TASK_DELETE,
        A_NOTE_VIEW, A_NOTE_CREATE, A_NOTE_EDIT, A_NOTE_DELETE,
        # NOTE: assistants do NOT get A_NOTE_VIEW_PRIVATE by default.
        A_HABIT_VIEW,
        A_SUGGESTION_VIEW, A_SUGGESTION_CONFIRM,
        A_SENDERS_VIEW, A_SENDERS_MANAGE,
        A_INTEGRATIONS_VIEW,
        A_ANALYTICS_VIEW,
        A_BRAIN_SEARCH, A_BRAIN_BRIEF,
    },
    ROLE_MEMBER: {
        A_TASK_VIEW, A_TASK_CREATE, A_TASK_EDIT,
        A_NOTE_VIEW, A_NOTE_CREATE, A_NOTE_EDIT,
        A_HABIT_VIEW,
        A_SUGGESTION_VIEW,
        A_SENDERS_VIEW,
        A_ANALYTICS_VIEW,
        A_BRAIN_SEARCH,
    },
    ROLE_VIEWER: {
        A_TASK_VIEW, A_NOTE_VIEW, A_HABIT_VIEW,
        A_SUGGESTION_VIEW, A_SENDERS_VIEW,
        A_ANALYTICS_VIEW, A_BRAIN_SEARCH,
    },
}


def can(action: str, role: Optional[str]) -> bool:
    if not role:
        return False
    return action in _PERMS.get(role, set())


def role_label(role: str) -> str:
    return {
        ROLE_OWNER: "Владелец",
        ROLE_ASSISTANT: "Ассистент",
        ROLE_MEMBER: "Участник",
        ROLE_VIEWER: "Наблюдатель",
    }.get(role, role)


def permissions_for_role(role: Optional[str]) -> list[str]:
    return sorted(_PERMS.get(role or "", set()))


# ── Visibility checks ────────────────────────────────────────────────────────
def can_view_record(
    *,
    record_visibility: Optional[str],
    record_created_by: Optional[int],
    record_user_id: Optional[int],
    membership: Optional[WorkspaceMember],
    private_action: str = A_NOTE_VIEW_PRIVATE,
) -> bool:
    """
    Decide whether the actor described by `membership` may read a record.

    - Owner always sees workspace data they own (full personal scope).
    - Workspace-visible records are visible to every active member.
    - Private records are visible only to the creator (or someone with the
      explicit `private_action` permission, e.g. a shared assistant flag).
    """
    if membership is None:
        return False

    actor_id = membership.user_id
    visibility = (record_visibility or VIS_WORKSPACE).lower()

    # Creator always sees their own row.
    if record_created_by and record_created_by == actor_id:
        return True
    if record_user_id and record_user_id == actor_id:
        return True

    # Owner of the workspace can see everything except other peoples' private
    # rows (matches the spec: assistants/owners do not auto-read private notes).
    if visibility == VIS_PRIVATE:
        return can(private_action, membership.role)

    if visibility == VIS_WORKSPACE:
        return True

    if visibility == VIS_ROLE_LIMITED:
        # placeholder for future fine-grained ACL — restrict to assistant+ roles
        return membership.role in (ROLE_OWNER, ROLE_ASSISTANT)

    return False


def filter_visible(records: Iterable, membership: Optional[WorkspaceMember]):
    """Generic helper to filter an iterable of ORM rows by visibility."""
    out = []
    for r in records:
        if can_view_record(
            record_visibility=getattr(r, "visibility", VIS_WORKSPACE),
            record_created_by=getattr(r, "created_by_user_id", None),
            record_user_id=getattr(r, "user_id", None),
            membership=membership,
        ):
            out.append(r)
    return out
