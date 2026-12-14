from datetime import date

from src.domain.tools import ToolContext
from src.tools.common import current_documents


def doc(family, status="approved", **dates):
    return {"doc_family": family, "scope": "vehicle", "status": status, "applies_to": []} | dates


def test_tools_serve_current_approved_version_per_family():
    documents = {
        "wb--v1-5": doc("vf3-wb", published_date="2025-06-18"),
        "wb--v1-6": doc("vf3-wb", published_date="2026-06-13"),
        "theon": doc("theon", status="retired", retrieved_at="2026-11-02"),
        "legacy": {"retrieved_at": "2026-11-06T00:00:00+00:00"},  # snapshot cũ, chưa có phiên bản
    }
    ctx = ToolContext(trace_id="t", session_id="s", request_id="r")
    assert current_documents(ctx, documents, date(2026, 11, 26)) == {"wb--v1-6", "legacy"}
    assert current_documents(ctx, documents, date(2026, 1, 1)) == {"wb--v1-5"}
