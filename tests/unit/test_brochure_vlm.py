"""Lỗi gọi Gemini được chuyển thành VLMError, không làm dừng cả lệnh ingest."""

from types import SimpleNamespace

import httpx2
import pytest

from src.ingestion.brochure.vlm import GeminiPageReader, VLMError


def _reader(error: Exception) -> GeminiPageReader:
    reader = GeminiPageReader("test-key", "fake-model", rpm=60_000)

    def fail(**_):
        raise error

    reader._client = SimpleNamespace(models=SimpleNamespace(generate_content=fail))
    return reader


@pytest.mark.parametrize(
    "error",
    [httpx2.RemoteProtocolError("Server disconnected"), httpx2.ReadTimeout("timeout")],
)
def test_network_errors_become_vlm_error_without_details(error):
    with pytest.raises(VLMError, match=type(error).__name__) as info:
        _reader(error).read_tables(b"\x89PNG", text_layer="")
    assert "test-key" not in str(info.value)


def test_daily_quota_stops_further_calls():
    from google.genai import errors

    quota = errors.APIError(
        429,
        {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "requests per day"}},
    )
    reader = _reader(quota)
    calls = []
    original = reader._client.models.generate_content

    def counted(**kwargs):
        calls.append(1)
        return original(**kwargs)

    reader._client.models.generate_content = counted
    with pytest.raises(VLMError, match="429"):
        reader.read_tables(b"\x89PNG", text_layer="")
    with pytest.raises(VLMError, match="hết quota"):
        reader.read_tables(b"\x89PNG", text_layer="")
    assert len(calls) == 1
