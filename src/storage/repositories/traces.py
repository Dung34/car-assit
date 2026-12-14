"""Ghi và đọc trace, phản hồi của người dùng cho từng trace."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from src.storage import tool_models as tm


class TraceStore:
    def __init__(self, sessions):
        self.sessions = sessions

    def record_trace(self, trace_id: str, payload: dict):
        from src.core.privacy import mask_payload

        with self.sessions.begin() as session:
            session.execute(
                insert(tm.traces).values(
                    trace_id=trace_id,
                    at=datetime.now(UTC),
                    snapshot_id=payload.get("snapshot_id"),
                    payload=mask_payload(payload),
                )
            )

    def trace(self, trace_id: str):
        with self.sessions() as session:
            return session.execute(
                select(tm.traces.c.payload).where(tm.traces.c.trace_id == trace_id)
            ).scalar_one_or_none()

    def record_feedback(self, trace_id: str, rating: int, comment: str | None):
        """Mỗi trace một phản hồi: gửi lại thì ghi đè rating, comment và thời điểm (upsert).
        `comment` đã được mask ở route."""
        from uuid import uuid4

        values = {"rating": rating, "comment": comment, "created_at": datetime.now(UTC)}
        with self.sessions.begin() as session:
            session.execute(
                insert(tm.feedback)
                .values(id=str(uuid4()), trace_id=trace_id, **values)
                .on_conflict_do_update(index_elements=[tm.feedback.c.trace_id], set_=values)
            )
