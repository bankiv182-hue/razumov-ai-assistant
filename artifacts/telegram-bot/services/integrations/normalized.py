from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Dict, Any, Optional


@dataclass
class NormalizedItem:
    """Common shape for emails and calendar events across providers."""
    source: str                       # 'gmail' | 'yandex' | 'google_calendar'
    external_id: str
    kind: str                         # 'email' | 'event'
    sender_email: Optional[str] = None
    sender_name: Optional[str] = None
    subject_or_title: Optional[str] = None
    snippet: Optional[str] = None
    body_text: Optional[str] = None
    received_at: Optional[datetime] = None
    starts_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None
    thread_id: Optional[str] = None
    participants: List[str] = field(default_factory=list)
    labels: List[str] = field(default_factory=list)
    raw_metadata: Dict[str, Any] = field(default_factory=dict)
    # Email-only metadata used by the triage pipeline. Safe defaults so
    # legacy callers (calendar events) don't have to set them.
    headers: Dict[str, str] = field(default_factory=dict)        # lowercased keys
    attachments: List[Dict[str, Any]] = field(default_factory=list)  # [{filename, mime, size}]
    to: str = ""
