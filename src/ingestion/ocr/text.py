"""Shared OCR text cleanup and block boundaries for trial and normal ingestion."""

import re
import unicodedata

from src.domain.documents import TextBlock


def clean_transcript(text: str) -> str:
    text = unicodedata.normalize("NFC", text).replace("\x00", "")
    return re.sub(r"^\[Đầu trang nguồn: [^\n]+\]\s*\n", "", text).strip()


def _blocks(text: str, context: str) -> list[TextBlock]:
    """Keep row boundaries, repeating the actual table column header on each piece."""
    result = []
    for paragraph in re.split(r"\n\s*\n", text):
        lines = paragraph.splitlines()
        header = context
        rows = []
        for line in lines:
            # Unit labels like [mm] are source text, not editorial brackets to remove.
            columns = [part.strip().casefold() for part in re.split(r"[|\t]", line) if part.strip()]
            is_header = any(
                part in {"số", "mạch", "đơn vị", "kích thước lốp", "hạng mục bảo dưỡng"}
                for part in columns
            )
            if ("|" in line or "\t" in line) and is_header:
                prefix = []
                if rows:
                    if len(rows) <= 4 and all(len(row) < 120 and "|" not in row for row in rows):
                        prefix = rows
                    else:
                        result.append(TextBlock(header=header, rows=rows))
                    rows = []
                header = "\n".join([context, *prefix, line])
            else:
                rows.append(line)
        if rows:
            result.append(TextBlock(header=header, rows=rows))
    return result
