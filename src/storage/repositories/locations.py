"""Transactional, repeatable imports into the structured locations table."""

import hashlib

from sqlalchemy import func, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from src.domain.locations import Location, LocationWriteResult
from src.storage.models import locations


class PostgresLocationStore:
    def __init__(self, sessions: sessionmaker[Session]) -> None:
        self.sessions = sessions

    def write_many(self, records: list[Location]) -> LocationWriteResult:
        counts = {"inserted": 0, "updated": 0, "unchanged": 0, "stale": 0}
        with self.sessions.begin() as session:
            # Serialize imports for a source, including classification and all batches.
            for source in sorted({record.source for record in records}):
                key = int.from_bytes(hashlib.sha256(source.encode()).digest()[:8], signed=True)
                session.execute(select(func.pg_advisory_xact_lock(key)))
            for start in range(0, len(records), 500):
                batch = records[start : start + 500]
                keys = [(record.source, record.entity_id) for record in batch]
                existing = {
                    (row.source, row.entity_id): row
                    for row in session.execute(
                        select(
                            locations.c.source,
                            locations.c.entity_id,
                            locations.c.content_hash,
                            locations.c.retrieved_at,
                            locations.c.source_updated_at,
                        ).where(tuple_(locations.c.source, locations.c.entity_id).in_(keys))
                    )
                }
                values = []
                for record in batch:
                    old = existing.get((record.source, record.entity_id))
                    if old and (
                        record.retrieved_at < old.retrieved_at
                        or (
                            record.source_updated_at is not None
                            and old.source_updated_at is not None
                            and record.source_updated_at < old.source_updated_at
                        )
                    ):
                        counts["stale"] += 1
                        continue
                    if old is None:
                        counts["inserted"] += 1
                    elif record.content_hash == old.content_hash:
                        counts["unchanged"] += 1
                    else:
                        counts["updated"] += 1
                    values.append(record.model_dump(mode="python"))
                if values:
                    statement = insert(locations).values(values)
                    session.execute(
                        statement.on_conflict_do_update(
                            index_elements=[locations.c.source, locations.c.entity_id],
                            set_={
                                field: statement.excluded[field]
                                for field in Location.model_fields
                                if field not in {"source", "entity_id"}
                            },
                        )
                    )
        return LocationWriteResult(**counts)
