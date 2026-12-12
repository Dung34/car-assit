"""Extract reviewable validity periods from downloaded VinFast sales-policy PDFs.

Run from the repo root:
    .venv/bin/python -m scripts.extract_sales_policy_validity extract --year 2026
    .venv/bin/python -m scripts.extract_sales_policy_validity auto-review --year 2026
    .venv/bin/python -m scripts.extract_sales_policy_validity apply --year 2026 --dry-run
    .venv/bin/python -m scripts.extract_sales_policy_validity apply --year 2026

The extract command never edits sales_policies.yaml. It writes candidates to a
separate review file. The apply command only copies documents explicitly marked
reviewed, after every candidate is marked reviewed or rejected.
"""

from __future__ import annotations

import argparse
import calendar
import hashlib
import os
import re
import tempfile
import unicodedata
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from scripts.scape.common.paths import source_path
from scripts.scape.sales.schema import SalesManifest, SalesSource, load_sales_manifest
from src.core.config import get_settings
from src.ingestion.validate import checksum_file

APP_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = APP_DIR / "data"
MANIFEST = DATA_DIR / "manifest/sales_policies.yaml"
REVIEW_FILE = DATA_DIR / "manifest/sales_policy_validity_review.yaml"
SCHEMA_VERSION = 1
MIN_TEXT_CHARACTERS = 120
MAX_EVIDENCE_CHARACTERS = 700

DATE_TOKEN = r"(?P<{name}>\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{4}})"
RANGE_RE = re.compile(
    rf"(?:từ|trong\s+(?:giai\s+đoạn|thời\s+gian)\s+từ)\s*(?:ngày\s*)?"
    rf"{DATE_TOKEN.format(name='start')}\s*"
    rf"(?:đến|tới|–|—)\s*(?:hết\s*)?(?:ngày\s*)?{DATE_TOKEN.format(name='end')}",
    re.IGNORECASE,
)
UNTIL_NOTICE_RE = re.compile(
    rf"(?:từ|áp\s+dụng\s+từ)\s*(?:ngày\s*)?{DATE_TOKEN.format(name='start')}\s*"
    r"(?:cho\s+)?đến\s+khi\s+có\s+thông\s+báo\s+(?:mới|khác)",
    re.IGNORECASE,
)
START_ONLY_RE = re.compile(
    rf"(?:áp\s+dụng\s+)?từ\s+ngày\s+{DATE_TOKEN.format(name='start')}",
    re.IGNORECASE,
)
END_ONLY_RE = re.compile(
    rf"(?:(?:đến|tới)\s*(?:hết\s*)?|không\s+muộn\s+hơn\s+)"
    rf"(?:ngày\s*)?{DATE_TOKEN.format(name='end')}",
    re.IGNORECASE,
)
START_MONTH_RE = re.compile(
    r"áp\s+dụng\s+từ\s+tháng\s+(?P<month>\d{1,2})[./-](?P<year>\d{4})",
    re.IGNORECASE,
)
IN_MONTH_RE = re.compile(
    r"(?:trong|từ)\s+tháng\s+(?P<month>\d{1,2})[./-](?P<year>\d{4})",
    re.IGNORECASE,
)
SECTION_RE = re.compile(
    r"^\s*(?:mục\s+)?(?P<number>\d{1,2})(?:[.)]|\s*[-:])\s*(?P<title>[^\n]{4,220})$",
    re.IGNORECASE,
)

UNNUMBERED_SECTIONS = {
    "nguyen tac ap dung cac chinh sach": "Nguyên tắc áp dụng các chính sách",
    "thoi gian ap dung chinh sach": "Thời gian áp dụng chính sách",
    "chinh sach duoc tai tro va thuc hien boi": ("Chính sách được tài trợ và thực hiện bởi"),
}

TRIGGER_PHRASES = (
    "thoi gian ap dung",
    "ap dung tu",
    "ap dung doi voi",
    "hieu luc",
    "dat coc",
    "nhan coc",
    "booking",
    "xuat hoa don",
    "trong giai doan",
    "den khi co thong bao",
    "den het ngay",
    "mua xe tu ngay",
)

MODEL_PATTERNS = (
    ("VF MPV 7", r"\bVF\s*MPV\s*7\b"),
    ("VF e34", r"\bVF\s*e\s*34\b"),
    ("VF 2", r"\bVF\s*2\b"),
    ("VF 3", r"\bVF\s*3\b"),
    ("VF 5", r"\bVF\s*5\b"),
    ("VF 6", r"\bVF\s*6\b"),
    ("VF 7", r"\bVF\s*7\b"),
    ("VF 8", r"\bVF\s*8\b"),
    ("VF 9", r"\bVF\s*9\b"),
    ("VF Wild", r"\bVF\s*Wild\b"),
    ("Minio Green", r"\bMinio\s+Green\b"),
    ("Herio Green", r"\bHerio\s+Green\b"),
    ("Nerio Green", r"\bNerio\s+Green\b"),
    ("Limo Green", r"\bLimo\s+Green\b"),
    ("EC Van", r"\bEC\s+Van\b"),
    ("Fadil", r"\bFadil\b"),
    ("LUX A2.0", r"\bLUX\s+A2[.]?0\b"),
    ("LUX SA2.0", r"\bLUX\s+SA2[.]?0\b"),
    ("President", r"\bPresident\b"),
)


def _now() -> str:
    return datetime.now(ZoneInfo("Asia/Ho_Chi_Minh")).isoformat(timespec="seconds")


def _load_yaml(path: Path) -> dict:
    if not path.is_file():
        raise ValueError(f"File does not exist: {path}")
    payload = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError(f"Expected a YAML mapping: {path}")
    return payload


def _write_yaml(path: Path, payload: dict, header: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as output:
            temporary = output.name
            output.write(header.rstrip() + "\n")
            yaml.safe_dump(payload, output, allow_unicode=True, sort_keys=False, width=1000)
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            Path(temporary).unlink(missing_ok=True)


def _plain(text: str) -> str:
    normalized = unicodedata.normalize("NFD", text.lower())
    without_marks = "".join(char for char in normalized if not unicodedata.combining(char))
    return without_marks.replace("đ", "d")


def _clean_line(text: str) -> str:
    cleaned = " ".join(text.replace("\u00a0", " ").split())
    # pypdf occasionally inserts a space inside Vietnamese words or dates.
    # Repair only forms observed in this source set so evidence stays auditable.
    for broken, repaired in {
        "đ ến": "đến",
        "Đ ến": "Đến",
        "đ ặt": "đặt",
        "Đ ặt": "Đặt",
        "đo ạn": "đoạn",
        "Đo ạn": "Đoạn",
        "d ụng": "dụng",
        "D ụng": "Dụng",
    }.items():
        cleaned = cleaned.replace(broken, repaired)
    cleaned = re.sub(r"(?<=\d)\s+(?=[./-]\s*\d)", "", cleaned)
    return re.sub(r"(?<=[./-])\s+(?=\d)", "", cleaned)


def _parse_date(value: str) -> str | None:
    parts = re.split(r"[./-]", value)
    if len(parts) != 3:
        return None
    try:
        parsed = date(int(parts[2]), int(parts[1]), int(parts[0]))
    except ValueError:
        return None
    return parsed.isoformat()


def _month_bounds(month: str, year: str) -> tuple[str, str] | None:
    try:
        month_number = int(month)
        year_number = int(year)
        final_day = calendar.monthrange(year_number, month_number)[1]
        return (
            date(year_number, month_number, 1).isoformat(),
            date(year_number, month_number, final_day).isoformat(),
        )
    except ValueError:
        return None


def _detect_date_basis(text: str, anchor: int | None = None) -> str:
    plain = _plain(text)
    date_position = anchor if anchor is not None else len(plain) // 2
    phrases = (
        ("invoice_date", ("xuat hoa don",)),
        ("booking_date", ("booking",)),
        ("deposit_date", ("dat coc", "nhan coc", "don dat coc")),
        ("delivery_date", ("giao xe", "nhan xe")),
        ("registration_date", ("dang ky xe",)),
        ("purchase_date", ("mua xe",)),
    )
    matches: list[tuple[int, str]] = []
    for basis, variants in phrases:
        for phrase in variants:
            for match in re.finditer(re.escape(phrase), plain):
                matches.append((abs(match.start() - date_position), basis))
    return min(matches)[1] if matches else "unspecified"


def _detect_models(text: str) -> list[str]:
    return [
        model for model, pattern in MODEL_PATTERNS if re.search(pattern, text, flags=re.IGNORECASE)
    ]


def _candidate_id(candidate: dict) -> str:
    material = "|".join(
        str(candidate.get(key) or "")
        for key in ("section", "valid_from", "valid_to", "end_condition", "date_basis")
    )
    evidence = candidate.get("evidence", {})
    material += f"|{evidence.get('page')}|{_plain(str(evidence.get('text', '')))}"
    return "period-" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]


def _span_is_available(span: tuple[int, int], occupied: list[tuple[int, int]]) -> bool:
    return not any(span[0] < used[1] and used[0] < span[1] for used in occupied)


def _make_candidate(
    *,
    section: str,
    valid_from: str | None,
    valid_to: str | None,
    end_condition: str,
    evidence_text: str,
    page: int,
    match_kind: str,
    match_anchor: int | None = None,
    date_precision: str = "day",
    date_derivation: str | None = None,
) -> dict:
    evidence_text = _clean_line(evidence_text)[:MAX_EVIDENCE_CHARACTERS]
    basis = _detect_date_basis(evidence_text, match_anchor)
    # Keep this conservative: nearby lines may describe a different table row.
    models = _detect_models(evidence_text)
    confidence = (
        "high" if valid_from and (valid_to or end_condition == "until_further_notice") else "medium"
    )
    if not section or section == "Không xác định":
        confidence = "medium" if confidence == "high" else "low"
    candidate = {
        "section": section or "Không xác định",
        "valid_from": valid_from,
        "valid_to": valid_to,
        "end_condition": end_condition,
        "date_basis": basis,
        "models": models,
        "evidence": {"page": page, "text": evidence_text},
        "match_kind": match_kind,
        "date_precision": date_precision,
        "confidence": confidence,
        "review_status": "pending",
    }
    if date_derivation:
        candidate["date_derivation"] = date_derivation
    candidate["period_id"] = _candidate_id(candidate)
    return {"period_id": candidate.pop("period_id"), **candidate}


def _extract_candidates(pages: list[str]) -> list[dict]:
    candidates: list[dict] = []
    seen: set[str] = set()
    current_section = "Không xác định"
    previous_lines: list[str] = []

    for page_number, page_text in enumerate(pages, start=1):
        lines = [_clean_line(line) for line in page_text.splitlines()]
        lines = [line for line in lines if line]
        for index, line in enumerate(lines):
            section_match = SECTION_RE.match(line)
            if section_match:
                current_section = (
                    f"{section_match.group('number')}. {_clean_line(section_match.group('title'))}"
                )
            else:
                heading_key = _plain(line).strip(" :")
                if heading_key in UNNUMBERED_SECTIONS:
                    current_section = UNNUMBERED_SECTIONS[heading_key]

            plain_line = _plain(line)
            preliminary_context = " ".join(previous_lines[-2:] + [line])
            if not any(phrase in _plain(preliminary_context) for phrase in TRIGGER_PHRASES):
                previous_lines = (previous_lines + [line])[-2:]
                continue

            evidence = line
            # Date ranges occasionally wrap onto the following line in extracted tables.
            if (
                "tu ngay" in plain_line
                and len(re.findall(r"\d{1,2}[./-]\d{1,2}[./-]\d{4}", line)) < 2
                and "den khi co thong bao" not in plain_line
                and index + 1 < len(lines)
            ):
                evidence = f"{line} {lines[index + 1]}"
            found_on_line: list[dict] = []
            occupied_spans: list[tuple[int, int]] = []

            for match in UNTIL_NOTICE_RE.finditer(evidence):
                start = _parse_date(match.group("start"))
                if start:
                    occupied_spans.append(match.span())
                    found_on_line.append(
                        _make_candidate(
                            section=current_section,
                            valid_from=start,
                            valid_to=None,
                            end_condition="until_further_notice",
                            evidence_text=evidence,
                            page=page_number,
                            match_kind="date_to_notice",
                            match_anchor=match.start(),
                        )
                    )

            for match in RANGE_RE.finditer(evidence):
                if not _span_is_available(match.span(), occupied_spans):
                    continue
                start = _parse_date(match.group("start"))
                end = _parse_date(match.group("end"))
                if start and end:
                    occupied_spans.append(match.span())
                    found_on_line.append(
                        _make_candidate(
                            section=current_section,
                            valid_from=start,
                            valid_to=end,
                            end_condition="fixed_date",
                            evidence_text=evidence,
                            page=page_number,
                            match_kind="date_range",
                            match_anchor=match.start(),
                        )
                    )

            for month_match in START_MONTH_RE.finditer(evidence):
                if _span_is_available(month_match.span(), occupied_spans):
                    bounds = _month_bounds(month_match.group("month"), month_match.group("year"))
                    if bounds:
                        occupied_spans.append(month_match.span())
                        found_on_line.append(
                            _make_candidate(
                                section=current_section,
                                valid_from=bounds[0],
                                valid_to=None,
                                end_condition="unspecified",
                                evidence_text=evidence,
                                page=page_number,
                                match_kind="start_month",
                                match_anchor=month_match.start(),
                                date_precision="month",
                                date_derivation="month_start",
                            )
                        )

            for month_match in IN_MONTH_RE.finditer(evidence):
                if _span_is_available(month_match.span(), occupied_spans) and (
                    "xuất hóa đơn" in line.lower() or "thời gian áp dụng" in line.lower()
                ):
                    bounds = _month_bounds(month_match.group("month"), month_match.group("year"))
                    if bounds:
                        occupied_spans.append(month_match.span())
                        found_on_line.append(
                            _make_candidate(
                                section=current_section,
                                valid_from=bounds[0],
                                valid_to=bounds[1],
                                end_condition="fixed_date",
                                evidence_text=evidence,
                                page=page_number,
                                match_kind="calendar_month",
                                match_anchor=month_match.start(),
                                date_precision="month",
                                date_derivation="calendar_month_bounds",
                            )
                        )

            for start_match in START_ONLY_RE.finditer(evidence):
                if _span_is_available(start_match.span(), occupied_spans):
                    start = _parse_date(start_match.group("start"))
                    if start:
                        occupied_spans.append(start_match.span())
                        found_on_line.append(
                            _make_candidate(
                                section=current_section,
                                valid_from=start,
                                valid_to=None,
                                end_condition="unspecified",
                                evidence_text=evidence,
                                page=page_number,
                                match_kind="start_date_only",
                                match_anchor=start_match.start(),
                            )
                        )

            for end_match in END_ONLY_RE.finditer(evidence):
                if _span_is_available(end_match.span(), occupied_spans):
                    end = _parse_date(end_match.group("end"))
                    if end:
                        occupied_spans.append(end_match.span())
                        found_on_line.append(
                            _make_candidate(
                                section=current_section,
                                valid_from=None,
                                valid_to=end,
                                end_condition="fixed_date",
                                evidence_text=evidence,
                                page=page_number,
                                match_kind="end_date_only",
                                match_anchor=end_match.start(),
                            )
                        )

            for candidate in found_on_line:
                if candidate["period_id"] not in seen:
                    seen.add(candidate["period_id"])
                    candidates.append(candidate)
            previous_lines = (previous_lines + [line])[-2:]
    return candidates


def _extract_document(item: dict) -> dict:
    doc_id = str(item.get("doc_id") or "")
    local_path = item.get("local_path")
    result = {
        "doc_id": doc_id,
        "title": item.get("title"),
        "archive_year": item.get("archive_year"),
        "local_path": local_path,
        "checksum_sha256": item.get("checksum_sha256"),
        "review_status": "pending",
        "extraction_status": "error",
        "page_count": 0,
        "text_character_count": 0,
        "effective_periods": [],
    }
    if not isinstance(local_path, str) or not local_path:
        result["error"] = "Missing local_path; run collect_sales_policies download first"
        return result
    pdf_path = DATA_DIR / local_path
    if not pdf_path.is_file():
        result["error"] = f"PDF does not exist: {pdf_path}"
        return result
    if checksum_file(pdf_path) != item.get("checksum_sha256"):
        result["error"] = "PDF checksum differs from the catalog; collect or inspect the source"
        return result
    try:
        reader = PdfReader(pdf_path)
        pages: list[str] = []
        for page in reader.pages:
            try:
                text = (
                    page.extract_text(extraction_mode="layout", layout_mode_space_vertically=False)
                    or ""
                )
            except (TypeError, ValueError):
                text = page.extract_text() or ""
            pages.append(text)
    except (OSError, PdfReadError, ValueError) as exc:
        result["error"] = str(exc)[:500]
        return result

    character_count = sum(len(_clean_line(text)) for text in pages)
    result["page_count"] = len(pages)
    result["text_character_count"] = character_count
    if character_count < MIN_TEXT_CHARACTERS:
        result["extraction_status"] = "needs_ocr"
        result["error"] = "PDF contains too little extractable text"
        return result
    result["effective_periods"] = _extract_candidates(pages)
    result["extraction_status"] = "extracted" if result["effective_periods"] else "no_candidates"
    return result


def _merge_previous_review(new_document: dict, old_document: dict | None) -> dict:
    if not old_document or old_document.get("checksum_sha256") != new_document.get(
        "checksum_sha256"
    ):
        return new_document
    old_periods = {
        period.get("period_id"): period
        for period in old_document.get("effective_periods", [])
        if isinstance(period, dict) and period.get("period_id")
    }
    for index, candidate in enumerate(new_document.get("effective_periods", [])):
        previous = old_periods.get(candidate.get("period_id"))
        if not previous:
            continue
        merged = dict(candidate)
        # Preserve deliberate reviewer decisions. Pending automatic values are refreshed.
        if previous.get("review_status") in {"reviewed", "rejected"}:
            for key in (
                "section",
                "valid_from",
                "valid_to",
                "end_condition",
                "date_basis",
                "models",
                "date_precision",
                "date_derivation",
                "start_condition",
                "review_status",
                "review_notes",
            ):
                if key in previous:
                    merged[key] = previous[key]
        elif "review_notes" in previous:
            merged["review_notes"] = previous["review_notes"]
        new_document["effective_periods"][index] = merged

    old_ids = set(old_periods)
    new_ids = {period["period_id"] for period in new_document.get("effective_periods", [])}
    if old_ids == new_ids:
        new_document["review_status"] = old_document.get("review_status", "pending")
        if "review_notes" in old_document:
            new_document["review_notes"] = old_document["review_notes"]
    return new_document


def extract(year: int, doc_id: str | None, limit: int | None) -> int:
    catalog = load_sales_manifest(MANIFEST)
    documents = []
    for source in catalog.sources:
        occurrences = catalog.discovery.documents[source.doc_id].occurrences
        location = next((row for row in occurrences if row.archive_year == year), None)
        if location is None:
            continue
        documents.append(
            source.model_dump(mode="json")
            | {
                "archive_year": year,
                "local_path": str(source_path(DATA_DIR / "raw", source).relative_to(DATA_DIR)),
                "status": "downloaded"
                if source.checksum_sha256 and source.retrieved_at
                else "pending",
            }
        )
    selected = [
        item
        for item in documents
        if isinstance(item, dict)
        and item.get("archive_year") == year
        and item.get("status") == "downloaded"
        and (doc_id is None or item.get("doc_id") == doc_id)
    ]
    if limit is not None:
        selected = selected[:limit]
    if not selected:
        raise ValueError("No downloaded documents matched the selection")

    previous_payload: dict = {}
    if REVIEW_FILE.is_file():
        previous_payload = _load_yaml(REVIEW_FILE)
    previous_by_id = {
        item.get("doc_id"): item
        for item in previous_payload.get("documents", [])
        if isinstance(item, dict) and item.get("archive_year") == year
    }
    retained = [
        item
        for item in previous_payload.get("documents", [])
        if isinstance(item, dict)
        and (
            item.get("archive_year") != year
            or item.get("doc_id") not in {doc.get("doc_id") for doc in selected}
        )
    ]

    extracted: list[dict] = []
    errors = 0
    for item in selected:
        result = _extract_document(item)
        result = _merge_previous_review(result, previous_by_id.get(result["doc_id"]))
        extracted.append(result)
        candidate_count = len(result.get("effective_periods", []))
        print(
            f"{result['extraction_status']:13} {result['doc_id']}: "
            f"{result['page_count']} pages, {candidate_count} candidates",
            flush=True,
        )
        if result["extraction_status"] in {"error", "needs_ocr"}:
            errors += 1

    payload = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": _now(),
        "source_manifest": str(MANIFEST.relative_to(DATA_DIR)),
        "instructions": [
            "Kiểm tra evidence.page và evidence.text trong PDF gốc.",
            "Đổi review_status của từng khoảng thành reviewed hoặc rejected.",
            "Chỉ đặt review_status của tài liệu thành reviewed khi mọi khoảng đã được xử lý.",
            "Chạy lệnh apply --dry-run trước khi cập nhật sales_policies.yaml.",
        ],
        "documents": retained + extracted,
    }
    _write_yaml(
        REVIEW_FILE,
        payload,
        "# Kết quả trích thời hạn tự động để kiểm tra; không phải dữ liệu RAG đã duyệt.",
    )
    print(f"Saved review candidates to {REVIEW_FILE}")
    return 1 if errors else 0


def _validated_reviewed_periods(review_document: dict) -> list[dict]:
    periods = review_document.get("effective_periods")
    if not isinstance(periods, list):
        raise ValueError(f"Invalid effective_periods for {review_document.get('doc_id')}")
    unresolved = [
        period.get("period_id", "unknown")
        for period in periods
        if not isinstance(period, dict)
        or period.get("review_status") not in {"reviewed", "rejected"}
    ]
    if unresolved:
        current_doc_id = review_document.get("doc_id")
        examples = ", ".join(unresolved[:5])
        raise ValueError(f"{current_doc_id} still has pending periods: {examples}")
    approved: list[dict] = []
    for period in periods:
        if period.get("review_status") != "reviewed":
            continue
        if not period.get("valid_from") and not period.get("valid_to"):
            raise ValueError(f"Reviewed period has no dates: {period.get('period_id')}")
        approved.append(
            {
                key: period.get(key)
                for key in (
                    "period_id",
                    "section",
                    "valid_from",
                    "valid_to",
                    "end_condition",
                    "date_basis",
                    "models",
                    "date_precision",
                    "date_derivation",
                    "start_condition",
                    "evidence",
                    "review_notes",
                )
                if key in period
            }
        )
    return approved


def _date_is_in_evidence(value: str | None, evidence: str) -> bool:
    if not value:
        return True
    parsed = date.fromisoformat(value)
    pattern = rf"(?<!\d)0?{parsed.day}[./-]\s*0?{parsed.month}[./-]\s*{parsed.year}(?!\d)"
    return re.search(pattern, evidence) is not None


def _candidate_matches_evidence(period: dict) -> bool:
    evidence = str(period.get("evidence", {}).get("text") or "")
    kind = period.get("match_kind")
    if kind in {"calendar_month", "start_month"}:
        value = period.get("valid_from")
        if not value:
            return False
        parsed = date.fromisoformat(value)
        return re.search(rf"0?{parsed.month}[./-]\s*{parsed.year}(?!\d)", evidence) is not None
    return _date_is_in_evidence(period.get("valid_from"), evidence) and _date_is_in_evidence(
        period.get("valid_to"), evidence
    )


def auto_review(year: int, doc_id: str | None) -> int:
    """Conservatively review candidates using evidence-preserving rules.

    This deliberately rejects funding/accounting periods and preserves an explicit
    source-error marker instead of inventing an end date for malformed source text.
    """
    payload = _load_yaml(REVIEW_FILE)
    selected = [
        item
        for item in payload.get("documents", [])
        if isinstance(item, dict)
        and item.get("archive_year") == year
        and (doc_id is None or item.get("doc_id") == doc_id)
    ]
    if not selected:
        raise ValueError("No review documents matched the selection")

    reviewed = 0
    rejected = 0
    malformed = 0
    empty = 0
    for document in selected:
        periods = document.get("effective_periods")
        if not isinstance(periods, list):
            raise ValueError(f"Invalid effective_periods for {document.get('doc_id')}")
        if document.get("extraction_status") == "no_candidates":
            document["review_status"] = "reviewed"
            document["review_notes"] = (
                "PDF không nêu ngày bắt đầu hoặc kết thúc hiệu lực rõ ràng; không suy diễn từ "
                "tên tài liệu."
            )
            empty += 1
            continue
        if document.get("extraction_status") != "extracted":
            raise ValueError(
                f"Cannot review {document.get('doc_id')}: {document.get('extraction_status')}"
            )

        for period in periods:
            if not isinstance(period, dict) or not _candidate_matches_evidence(period):
                period_id = period.get("period_id") if isinstance(period, dict) else "unknown"
                raise ValueError(
                    f"Candidate does not match its evidence: "
                    f"{document.get('doc_id')} / {period_id}"
                )
            context = _plain(
                f"{period.get('section', '')} {period.get('evidence', {}).get('text', '')}"
            )
            funding_reference = any(
                phrase in context
                for phrase in (
                    "chinh sach duoc tai tro boi",
                    "chi phi uu dai sac phat sinh",
                    "tai tro tai chinh chinh sach uu dai",
                    "chi tra tai chinh chinh sach uu dai",
                )
            )
            if funding_reference:
                period["review_status"] = "rejected"
                period["review_notes"] = (
                    "Mốc này mô tả phân bổ chi phí hoặc bên tài trợ, không phải thời hạn khách "
                    "hàng được áp dụng chính sách."
                )
                rejected += 1
                continue

            evidence = str(period.get("evidence", {}).get("text") or "")
            if re.search(r"đến\s+hết\s+tháng\s+\d{1,2}[./-]\d{1,2}[./-]\d{4}", evidence, re.I):
                period["review_status"] = "reviewed"
                period["end_condition"] = "source_date_malformed"
                period["review_notes"] = (
                    "Nguồn PDF in mốc kết thúc sai định dạng 'tháng DD/MM/YYYY'; chỉ lưu ngày "
                    "bắt đầu và không tự đoán ngày kết thúc."
                )
                malformed += 1
                reviewed += 1
                continue

            period["review_status"] = "reviewed"
            if re.search(r"từ\s+ngày\s+phê\s+duyệt", evidence, re.I):
                period["start_condition"] = "approval_date"
                period["review_notes"] = (
                    "Nguồn ghi thời điểm bắt đầu là 'ngày Phê duyệt' và không nêu ngày số; "
                    "valid_from được để trống, chỉ lưu hạn kết thúc viết trong PDF."
                )
            elif period.get("date_derivation") == "calendar_month_bounds":
                period["review_notes"] = (
                    "Nguồn chỉ ghi tháng; valid_from và valid_to là ngày đầu và ngày cuối của "
                    "tháng dương lịch được chuẩn hóa tự động."
                )
            elif period.get("date_derivation") == "month_start":
                period["review_notes"] = (
                    "Nguồn ghi 'từ tháng'; valid_from được chuẩn hóa thành ngày đầu tiên của "
                    "tháng, không phải ngày viết nguyên văn trong PDF."
                )
            else:
                period["review_notes"] = (
                    "Ngày và loại điều kiện đã được đối chiếu với câu dẫn chứng trên trang PDF."
                )
            reviewed += 1

        document["review_status"] = "reviewed"
        document["review_notes"] = (
            "Rà soát tự động bảo thủ: đối chiếu từng ngày với evidence; loại mốc tài trợ/chi phí; "
            "không suy diễn ngày bị thiếu hoặc sai định dạng trong nguồn."
        )

    payload["reviewed_at"] = _now()
    payload["review_method"] = "deterministic_evidence_validation_v1"
    _write_yaml(
        REVIEW_FILE,
        payload,
        "# Kết quả trích thời hạn đã đối chiếu với dẫn chứng trong PDF gốc.",
    )
    print(
        f"Reviewed {len(selected)} documents: {reviewed} periods accepted "
        f"({malformed} with malformed source end dates), {rejected} funding periods rejected, "
        f"{empty} documents with no explicit dates"
    )
    return 0


def apply_review(year: int, doc_id: str | None, dry_run: bool) -> int:
    review = _load_yaml(REVIEW_FILE)
    review_documents = [
        item
        for item in review.get("documents", [])
        if isinstance(item, dict)
        and item.get("archive_year") == year
        and (doc_id is None or item.get("doc_id") == doc_id)
        and item.get("review_status") == "reviewed"
    ]
    if not review_documents:
        raise ValueError("No documents are marked review_status: reviewed")

    manifest = _load_yaml(MANIFEST)
    SalesManifest.model_validate(manifest)
    sources = {source["doc_id"]: source for source in manifest["sources"]}
    approved_by_id = {}
    for document in review_documents:
        identity = document["doc_id"]
        source = sources.get(identity)
        if source is None or source["checksum_sha256"] != document.get("checksum_sha256"):
            raise ValueError(f"Reviewed checksum no longer matches the source: {identity}")
        path = source_path(DATA_DIR / "raw", SalesSource.model_validate(source))
        if not path.is_file() or checksum_file(path) != source["checksum_sha256"]:
            raise ValueError(f"PDF is missing or changed since review: {identity}")
        approved_by_id[identity] = _validated_reviewed_periods(document)

    period_count = sum(len(periods) for periods in approved_by_id.values())
    if dry_run:
        print(f"Dry run OK: {len(approved_by_id)} documents and {period_count} reviewed periods")
        return 0
    applied_at = _now()
    manifest.setdefault("validity", {})
    for identity, periods in approved_by_id.items():
        manifest["validity"][identity] = {
            "checksum_sha256": sources[identity]["checksum_sha256"],
            "validity_review_status": "reviewed",
            "validity_reviewed_at": applied_at,
            "effective_periods": periods,
        }
    SalesManifest.model_validate(manifest)
    _write_yaml(MANIFEST, manifest, "# Catalog PDF chính sách bán hàng; thời hạn trong validity.")
    print(f"Applied {period_count} periods to {len(approved_by_id)} documents in {MANIFEST}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    subparsers = parser.add_subparsers(dest="action", required=True)

    extract_parser = subparsers.add_parser("extract", help="Create or refresh review candidates")
    extract_parser.add_argument("--year", type=int, default=2026)
    extract_parser.add_argument("--doc-id", help="Process one document")
    extract_parser.add_argument(
        "--limit", type=int, help="Process only the first N matching documents"
    )

    apply_parser = subparsers.add_parser("apply", help="Apply explicitly reviewed candidates")
    apply_parser.add_argument("--year", type=int, default=2026)
    apply_parser.add_argument("--doc-id", help="Apply one reviewed document")
    apply_parser.add_argument(
        "--dry-run", action="store_true", help="Validate without editing the manifest"
    )

    review_parser = subparsers.add_parser(
        "auto-review", help="Validate every candidate against its PDF evidence"
    )
    review_parser.add_argument("--year", type=int, default=2026)
    review_parser.add_argument("--doc-id", help="Review one document")

    for command in (extract_parser, apply_parser, review_parser):
        command.add_argument("--data-dir", type=Path, help="Override DATA_DIR")
    args = parser.parse_args()
    global DATA_DIR, MANIFEST, REVIEW_FILE
    configured = args.data_dir or get_settings().data_dir
    DATA_DIR = configured if configured.is_absolute() else APP_DIR / configured
    MANIFEST = DATA_DIR / "manifest/sales_policies.yaml"
    REVIEW_FILE = DATA_DIR / "manifest/sales_policy_validity_review.yaml"
    if args.action == "extract":
        if args.limit is not None and args.limit < 1:
            parser.error("--limit must be at least 1")
        return extract(args.year, args.doc_id, args.limit)
    if args.action == "auto-review":
        return auto_review(args.year, args.doc_id)
    return apply_review(args.year, args.doc_id, args.dry_run)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, yaml.YAMLError) as exc:
        raise SystemExit(f"Sales-policy validity extraction failed: {exc}") from exc
