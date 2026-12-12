"""VinFast OM API requests, URL checks and shared request throttling."""

import json
import threading
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

API_ROOT = "https://omapi.vinfastauto.com/fe/v1"
MAX_RESPONSE_BYTES = 15_000_000
HEADERS = {"User-Agent": "Team4.1-VinFastManualCollector/1.0"}


class RateLimiter:
    def __init__(self, interval: float = 0.2) -> None:
        self.interval = interval
        self.lock = threading.Lock()
        self.next_at = 0.0

    def wait(self) -> None:
        with self.lock:
            remaining = self.next_at - time.monotonic()
            if remaining > 0:
                time.sleep(remaining)
            self.next_at = time.monotonic() + self.interval


def menu_url(model: str, year: int | str, chapter: str | None = None) -> str:
    # The API expects model_name, rather than model_code, in carModel.
    params = {
        "carModel": model,
        "version": str(year),
        "lang": "vi",
        "country": "vn",
        "content": "chapter",
    }
    if chapter is not None:
        params["chapter"] = chapter
    return f"{API_ROOT}/menu?{urlencode(params)}"


def is_manual_pdf(uri: object) -> bool:
    if not isinstance(uri, str):
        return False
    url = urlsplit(uri)
    return (
        url.scheme == "https"
        and url.hostname == "om.vinfastauto.com"
        and url.username is None
        and url.password is None
        and url.path.lower().endswith(".pdf")
    )


def request_json(uri: str, limiter: RateLimiter) -> dict:
    url = urlsplit(uri)
    if (
        url.scheme != "https"
        or url.hostname != "omapi.vinfastauto.com"
        or url.username
        or url.password
        or url.path not in {"/fe/v1/carModel", "/fe/v1/menu"}
    ):
        raise ValueError(f"Unexpected OM API URL: {uri}")
    last_error = None
    for attempt in range(3):
        limiter.wait()
        try:
            with urlopen(Request(uri, headers=HEADERS), timeout=40) as response:
                final = urlsplit(response.geturl())
                if (final.scheme, final.netloc, final.path) != (url.scheme, url.netloc, url.path):
                    raise ValueError("API redirect left the requested endpoint")
                data = response.read(MAX_RESPONSE_BYTES + 1)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise ValueError("API response exceeds size limit")
            payload = json.loads(data)
            if not isinstance(payload, dict) or payload.get("success") is not True:
                raise ValueError("OM API returned an invalid or unsuccessful response")
            return payload
        except (OSError, ValueError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(1 + 2 * attempt)
    raise ValueError(f"API request failed after 3 attempts: {last_error}")
