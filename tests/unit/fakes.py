"""Test double dùng chung cho unit test retrieval và generation (không gọi API)."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from src.core.errors import LLMError
from src.domain.documents import Chunk, RetrievedChunk
from src.domain.ports import LLMResponse
from src.retrieval.tokenize import tokenize
from src.storage.repositories.documents import text_sha256

FIXTURE = Path(__file__).parents[1] / "fixtures" / "retrieval" / "chunks.jsonl"
CONTRACT = Path(__file__).parents[1] / "fixtures" / "contract"


def load_chunks() -> list[Chunk]:
    with FIXTURE.open(encoding="utf-8") as f:
        return [Chunk.model_validate(json.loads(line)) for line in f if line.strip()]


def write_snapshot(directory: Path, payload: bytes, snapshot_id: str = "snap-fixture-0001") -> Path:
    """Ghi chunks.jsonl + snapshot.json đúng định dạng `load_snapshot` đọc."""
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "chunks.jsonl").write_bytes(payload)
    meta = {
        "snapshot_id": snapshot_id,
        "chunks_file": "chunks.jsonl",
        "chunks_sha256": hashlib.sha256(payload).hexdigest(),
    }
    (directory / "snapshot.json").write_text(json.dumps(meta), encoding="utf-8")
    return directory


class FakeEmbedder:
    """Vector tất định kiểu bag-of-words: mỗi token cộng 1 vào ô hash(token) % dim.

    Text trùng nhiều token thì cosine cao, nên test xếp hạng đoán trước được.
    Ghi lại các lần gọi để kiểm tra chunk đã có embedding không bị embed lại.
    """

    def __init__(self, dim: int = 64, model_name: str = "fake/bow-64") -> None:
        self.dim = dim
        self.model_name = model_name
        self.calls: list[list[str]] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        return [self._vector(t) for t in texts]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]

    def _vector(self, text: str) -> list[float]:
        v = [0.0] * self.dim
        for token in tokenize(text):
            v[int(hashlib.md5(token.encode()).hexdigest(), 16) % self.dim] += 1.0
        return v


def load_retrieved() -> list[RetrievedChunk]:
    """Context mẫu cho Generation: 3 chunk hybrid_rrf trong fixture contract."""
    data = json.loads((CONTRACT / "retrieved.json").read_text(encoding="utf-8"))
    return [RetrievedChunk.model_validate(r) for r in data]


def load_documents() -> dict[str, dict]:
    """doc_id → Document (JSON) của fixture contract, cùng dạng `Snapshot.documents`."""
    with (CONTRACT / "documents.jsonl").open(encoding="utf-8") as f:
        docs = [json.loads(line) for line in f if line.strip()]
    return {d["doc_id"]: d for d in docs}


class FakeVectorStore:
    """Thay `PgVectorStore` trong unit test, lưu trong RAM.

    score = cosine similarity, sắp (-score, chunk_id) như câu SQL `order by distance, chunk_id`.
    """

    def __init__(self) -> None:
        self._rows: dict[str, dict[str, tuple[Chunk, list[float]]]] = {}

    def existing_ids(self, model: str) -> set[str]:
        return set(self._rows.get(model, {}))

    def get_chunks(self, model: str, chunk_ids: set[str] | None = None) -> dict[str, Chunk]:
        return {
            chunk_id: c
            for chunk_id, (c, _) in self._rows.get(model, {}).items()
            if chunk_ids is None or chunk_id in chunk_ids
        }

    def vectors_by_text(self, model: str, hashes: set[str]) -> dict[str, list[float]]:
        return {
            sha: vector
            for chunk, vector in self._rows.get(model, {}).values()
            if (sha := text_sha256(chunk.text)) in hashes
        }

    def add(self, model: str, items: list[tuple[Chunk, list[float]]]) -> None:
        rows = self._rows.setdefault(model, {})
        for chunk, vector in items:
            rows[chunk.chunk_id] = (chunk, vector)

    def delete_doc(self, doc_id: str) -> None:
        for rows in self._rows.values():
            for chunk_id in [k for k, (c, _) in rows.items() if c.doc_id == doc_id]:
                del rows[chunk_id]

    def search(
        self, model: str, query: list[float], top_k: int, doc_ids: set[str] | None = None
    ) -> list[tuple[Chunk, float]]:
        if top_k <= 0:
            return []
        scored = [
            (c, _cosine(v, query))
            for c, v in self._rows.get(model, {}).values()
            if doc_ids is None or c.doc_id in doc_ids
        ]
        return sorted(scored, key=lambda x: (-x[1], x[0].chunk_id))[:top_k]


def _cosine(a: list[float], b: list[float]) -> float:
    norm = math.hypot(*a) * math.hypot(*b)
    return sum(x * y for x, y in zip(a, b, strict=True)) / norm if norm else 0.0


class FakeLLM:
    """Implement `LLMClient`: trả text cho trước (hoặc raise `error`), ghi lại prompt đã nhận."""

    model = "fake/llm"

    def __init__(
        self, text: str = "Đèn vàng nghĩa là áp suất lốp thấp [1].", error: LLMError | None = None
    ) -> None:
        self.text = text
        self.error = error
        self.prompts: list[str] = []

    def complete(
        self, prompt: str, *, temperature: float = 0.0, max_tokens: int = 1024
    ) -> LLMResponse:
        self.prompts.append(prompt)
        if self.error:
            raise self.error
        return LLMResponse(text=self.text, model="fake/llm-served", input_tokens=7, output_tokens=2)


class InMemoryVehicleQueries:
    """Cùng hợp đồng với `VehicleQueries` nhưng lọc trên dữ liệu trong bộ nhớ (unit test):
    `docs` là doc_id → metadata, `facts` là bảng → các dòng.

    Mỗi hàm làm đúng điều kiện WHERE của câu SQL tương ứng; thêm cột `doc_*` như join fact_batches.
    """

    def __init__(self, snapshot_id=None, catalog=None, docs=None, facts=None):
        self.snapshot_id = snapshot_id
        self.catalog = catalog or []
        self.docs = docs or {}
        self.facts = facts or {}

    def _meta(self, row: dict) -> dict:
        doc = self.docs.get(row["doc_id"], {})
        return row | {
            "doc_title": doc.get("title"),
            "doc_source_uri": doc.get("source_uri"),
            "doc_retrieved_at": doc.get("retrieved_at"),
            "doc_effective_date": doc.get("effective_date"),
        }

    def _rows(self, kind, keep, key=None):
        rows = [self._meta(r) for r in self.facts.get(kind, []) if keep(r)]
        return sorted(rows, key=key) if key else rows

    @staticmethod
    def _line(row, line_key):
        return line_key is None or row.get("line_key") in (None, line_key)

    @staticmethod
    def _current(row, at):
        from src.domain.versions import day

        return day(row["valid_from"]) <= at and (
            row["valid_to"] is None or day(row["valid_to"]) >= at
        )

    def snapshot(self, snapshot_id=None):
        if self.snapshot_id and snapshot_id in (None, self.snapshot_id):
            return {"snapshot_id": self.snapshot_id, "catalog": self.catalog}
        return None

    def documents(self, snapshot_id):
        return self.docs

    def model_facts(self, snapshot_id, kind, model):
        return self._rows(kind, lambda r: r["model"] == model, key=lambda r: r["row_id"])

    def lines(self, snapshot_id):
        seen = {
            (r["model"], r["line_key"], r["line_name"])
            for r in self.facts.get("vehicle_versions", [])
            if r.get("line_key")
        }
        return [{"model": m, "line_key": k, "line_name": n} for m, k, n in sorted(seen)]

    def versions(self, snapshot_id, model):
        return self._rows(
            "vehicle_versions", lambda r: r["model"] == model, key=lambda r: r["version_key"]
        )

    def prices(self, snapshot_id, version_keys):
        return self._rows(
            "prices", lambda r: r["version_key"] in version_keys, key=lambda r: str(r["valid_from"])
        )

    def colors(self, snapshot_id, model, line_key):
        return self._rows("colors", lambda r: r["model"] == model and self._line(r, line_key))

    def promotions(self, snapshot_id, model, line_key, at):
        return self._rows(
            "promotions",
            lambda r: r["model"] == model and self._line(r, line_key) and self._current(r, at),
        )

    def sections(self, snapshot_id, model, line_key, sections):
        return self._rows(
            "vehicle_sections",
            lambda r: r["model"] == model and self._line(r, line_key) and r["section"] in sections,
            key=lambda r: (r.get("line_key") or "", r["section"], r["seq"]),
        )

    def specs(self, snapshot_id, model, version_keys, attributes=None):
        return self._rows(
            "specs",
            lambda r: r["model"] == model
            and (r["version_key"] is None or r["version_key"] in version_keys)
            and (not attributes or r["attribute"] in attributes),
            key=lambda r: r["attribute"],
        )

    def cheapest_prices(
        self, snapshot_id, at, models=None, budget_min=None, budget_max=None, version_keys=None
    ):
        versions = {
            v["version_key"]: v
            for v in self.facts.get("vehicle_versions", [])
            if (models is None or v["model"] in models)
            and (version_keys is None or v["version_key"] in version_keys)
        }
        best = {}
        for price in self._rows(
            "prices",
            lambda r: r["version_key"] in versions
            and r["date_basis"] == "unspecified"
            and self._current(r, at),
        ):
            version = versions[price["version_key"]]
            key = (version["model"], version.get("line_key"))
            if key not in best or price["list_price_vnd"] < best[key]["list_price_vnd"]:
                best[key] = price | {
                    "model": version["model"],
                    "line_key": version.get("line_key"),
                    "line_name": version.get("line_name"),
                    "version_name": version["version_name"],
                }
        rows = [
            r
            for r in best.values()
            if (budget_min is None or r["list_price_vnd"] >= budget_min)
            and (budget_max is None or r["list_price_vnd"] <= budget_max)
        ]
        return sorted(rows, key=lambda r: r["list_price_vnd"])

    def version_specs(self, snapshot_id, models, attributes):
        versions = self.facts.get("vehicle_versions", [])
        return [
            spec | {"for_version": v["version_key"], "version_name": v["version_name"]}
            for spec in self._rows(
                "specs",
                lambda r: r["model"] in models
                and r["attribute"] in attributes
                and r["value_num"] is not None,
            )
            for v in versions
            if v["model"] == spec["model"] and spec["version_key"] in (None, v["version_key"])
        ]

    def images_for_refs(self, snapshot_id, refs):
        facts = self.facts
        colors = {f"table:colors/{c['row_id']}": c for c in facts.get("colors", [])}
        sections = {
            f"table:vehicle_sections/{r['row_id']}": r for r in facts.get("vehicle_sections", [])
        }
        rows = []
        for ref in refs:
            if ref in colors:
                cited = colors[ref]
                by_locator = {c["source_locator"]: c for c in facts.get("colors", [])}
                rows += [
                    i
                    | {
                        k: by_locator.get(i["source_locator"], {}).get(k)
                        for k in ("color_group", "hex", "surcharge_vnd")
                    }
                    | {"cited_ref": ref}
                    for i in facts.get("vehicle_images", [])
                    if i["context"] == "color"
                    and (i["model"], i.get("line_key")) == (cited["model"], cited.get("line_key"))
                ]
            elif ref in sections:
                s = sections[ref]
                rows += [
                    i | {"cited_ref": ref}
                    for i in facts.get("vehicle_images", [])
                    if (i["model"], i.get("line_key"), i["context"])
                    == (s["model"], s.get("line_key"), s["section"])
                ]
        return rows

    def cover_images(self, snapshot_id):
        covers = {}
        for row in sorted(self.facts.get("vehicle_images", []), key=lambda r: r["seq"]):
            if row["context"] == "color":
                covers.setdefault(row["model"], row["checksum_sha256"])
        return covers

    def image(self, snapshot_id, checksum):
        return next(
            (
                {"local_path": i["local_path"], "content_type": i["content_type"]}
                for i in self.facts.get("vehicle_images", [])
                if i["checksum_sha256"] == checksum
            ),
            None,
        )

    def fee_rules(self, snapshot_id, regions, at):
        return self._rows("fee_rules", lambda r: r["region"] in regions and self._current(r, at))
