"""Notes feature: free-form input → AI-structured note + semantic search.

Backward-compatible additive feature. Does NOT modify tasks/habits.
"""
import json
import math
from datetime import datetime
from typing import List, Optional, Dict, Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, delete, or_

from database.models import Note, User
from services.ai_service import structure_note, embed_text, semantic_rank_notes


async def create_note(session: AsyncSession, user: User, raw_text: str) -> Note:
    """Create a note: store raw text, run AI structuring + embedding."""
    raw_text = (raw_text or "").strip()
    if not raw_text:
        raise ValueError("raw_text required")

    structured: Dict[str, Any] = {}
    try:
        structured = await structure_note(raw_text)
    except Exception:
        structured = {"summary": raw_text[:300], "key_points": [], "action_items": [], "tags": []}

    embedding: Optional[List[float]] = None
    try:
        embedding = await embed_text(raw_text + "\n" + (structured.get("summary") or ""))
    except Exception:
        embedding = None

    note = Note(
        user_id=user.id,
        raw_text=raw_text,
        structured_json=json.dumps(structured, ensure_ascii=False),
        summary=(structured.get("summary") or "")[:1000],
        tags_csv=",".join((structured.get("tags") or [])[:20])[:500],
        has_action_items=bool(structured.get("action_items")),
        is_important=bool(structured.get("important")),
        embedding_json=json.dumps(embedding) if embedding else None,
    )
    session.add(note)
    await session.commit()
    await session.refresh(note)
    return note


async def list_notes(
    session: AsyncSession, user: User,
    *, limit: int = 100, only_action_items: bool = False, only_important: bool = False,
) -> List[Note]:
    q = select(Note).where(Note.user_id == user.id)
    if only_action_items:
        q = q.where(Note.has_action_items == True)
    if only_important:
        q = q.where(Note.is_important == True)
    q = q.order_by(Note.created_at.desc()).limit(limit)
    res = await session.execute(q)
    return res.scalars().all()


async def get_note(session: AsyncSession, note_id: int, user: User) -> Optional[Note]:
    res = await session.execute(
        select(Note).where(Note.id == note_id, Note.user_id == user.id)
    )
    return res.scalar_one_or_none()


async def delete_note(session: AsyncSession, note_id: int, user: User) -> bool:
    res = await session.execute(
        delete(Note).where(Note.id == note_id, Note.user_id == user.id)
    )
    await session.commit()
    return res.rowcount > 0


def _cosine(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


async def search_notes(
    session: AsyncSession, user: User, query: str, *, limit: int = 10,
) -> List[Dict[str, Any]]:
    """Hybrid search: substring match + embedding cosine similarity → AI re-rank.

    Returns list of {note, score, reason}.
    """
    query = (query or "").strip()
    if not query:
        return []

    res = await session.execute(
        select(Note).where(Note.user_id == user.id).order_by(Note.created_at.desc()).limit(500)
    )
    notes: List[Note] = res.scalars().all()
    if not notes:
        return []

    # Embedding similarity
    q_emb: Optional[List[float]] = None
    try:
        q_emb = await embed_text(query)
    except Exception:
        q_emb = None

    scored: List[Dict[str, Any]] = []
    q_lower = query.lower()
    for n in notes:
        sim = 0.0
        if q_emb and n.embedding_json:
            try:
                sim = _cosine(q_emb, json.loads(n.embedding_json))
            except Exception:
                sim = 0.0
        # boost for substring hit
        text_blob = f"{n.raw_text}\n{n.summary or ''}\n{n.tags_csv or ''}".lower()
        if q_lower in text_blob:
            sim = max(sim, 0.55) + 0.15
        scored.append({"note": n, "score": sim})

    scored.sort(key=lambda x: x["score"], reverse=True)
    top = scored[: max(limit * 3, 15)]

    # Optional AI rerank for the top candidates (best UX, gracefully degrades)
    try:
        reranked_ids = await semantic_rank_notes(
            query=query,
            candidates=[
                {"id": s["note"].id, "summary": s["note"].summary or s["note"].raw_text[:200]}
                for s in top
            ],
            limit=limit,
        )
        if reranked_ids:
            id_order = {nid: i for i, nid in enumerate(reranked_ids)}
            top.sort(key=lambda s: id_order.get(s["note"].id, 999))
    except Exception:
        pass

    return top[:limit]
