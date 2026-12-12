"""Ingestion errors; API owners may map these to the existing HTTP error schema."""


class IngestionError(ValueError):
    """Invalid source content or metadata."""


class UnsupportedFormatError(IngestionError):
    """The week-1 pipeline only supports PDF and Markdown."""
