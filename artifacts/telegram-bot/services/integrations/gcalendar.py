"""Google Calendar integration via raw REST API."""
from datetime import datetime, timedelta, timezone
from typing import List, Dict
import httpx

from .normalized import NormalizedItem
from .oauth_google import get_access_token


GCAL_API = "https://www.googleapis.com/calendar/v3"


def _parse_dt(s: str):
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s.replace("Z", "+00:00")
        d = datetime.fromisoformat(s)
        if d.tzinfo:
            d = d.astimezone(timezone.utc).replace(tzinfo=None)
        return d
    except Exception:
        return None


class GoogleCalendarSource:
    name = "google_calendar"

    @staticmethod
    async def fetch_recent(creds: Dict, max_results: int = 30, days_ahead: int = 14) -> List[NormalizedItem]:
        token = await get_access_token(creds)
        time_min = datetime.utcnow().replace(microsecond=0).isoformat() + "Z"
        time_max = (datetime.utcnow() + timedelta(days=days_ahead)).replace(microsecond=0).isoformat() + "Z"
        async with httpx.AsyncClient(timeout=30) as cli:
            r = await cli.get(
                f"{GCAL_API}/calendars/primary/events",
                headers={"Authorization": f"Bearer {token}"},
                params={
                    "maxResults": max_results,
                    "timeMin": time_min,
                    "timeMax": time_max,
                    "singleEvents": "true",
                    "orderBy": "startTime",
                },
            )
            r.raise_for_status()
            data = r.json()

        items: List[NormalizedItem] = []
        for ev in data.get("items", []):
            start = ev.get("start", {})
            end = ev.get("end", {})
            starts_at = _parse_dt(start.get("dateTime") or start.get("date"))
            ends_at = _parse_dt(end.get("dateTime") or end.get("date"))
            organizer = ev.get("organizer", {})
            attendees = [a.get("email") for a in (ev.get("attendees") or []) if a.get("email")]
            items.append(NormalizedItem(
                source="google_calendar",
                external_id=ev.get("id", ""),
                kind="event",
                sender_email=(organizer.get("email") or "").lower() or None,
                sender_name=organizer.get("displayName"),
                subject_or_title=ev.get("summary") or "(без названия)",
                snippet=(ev.get("description") or "")[:200],
                body_text=ev.get("description") or "",
                received_at=_parse_dt(ev.get("created")),
                starts_at=starts_at,
                ends_at=ends_at,
                participants=attendees,
                labels=[ev.get("status", "")],
                raw_metadata={"location": ev.get("location"), "htmlLink": ev.get("htmlLink")},
            ))
        return items
