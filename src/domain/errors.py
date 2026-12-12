"""Document identity and metadata conflicts shared by storage and ingestion."""

import json


class DocumentConflictError(ValueError):
    """An existing identity cannot be reused for different source bytes."""


class MetadataConflictError(DocumentConflictError):
    def __init__(self, doc_id: str, changes: dict, *, identity: bool = False) -> None:
        self.changes = changes
        action = (
            "Use the stored doc_id/format; identity changes require a separate operation"
            if identity
            else "Use --update-metadata to apply these changes explicitly"
        )
        super().__init__(
            f"Metadata conflict for {doc_id}: "
            f"{json.dumps(changes, ensure_ascii=False, default=str)}. {action}"
        )
