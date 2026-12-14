"""Tra chunk gốc của snapshot mà request đang dùng; không sinh câu trả lời.

`live.at(snapshot_id)`: `documents` (doc_id → metadata) và retriever theo method của snapshot đó,
vd. `LiveRetrievers`. `rerank` bọc retriever giống /agent/chat. Không dựng lại index mỗi lần gọi.
"""

from src.domain.documents import SearchFilter
from src.domain.tools import ToolResult, ToolSource
from src.retrieval.filters import allowed_doc_ids
from src.tools.common import no_data


class SearchDocs:
    def __init__(self, live, rerank=None):
        self.live = live
        self.rerank = rerank or (lambda retriever: retriever)

    def run(self, args, ctx):
        served = self.live.at(ctx.snapshot_id)
        documents = served.documents
        if not documents:
            return no_data("Chưa có tài liệu trong index đang phục vụ")
        requested = SearchFilter(
            doc_ids=args.doc_ids,
            model=args.model,
            model_year=args.model_year,
            doc_type=args.doc_types,
            language=args.language,
            vehicle_group=args.vehicle_group,
            as_of=ctx.as_of,
            all_versions=args.all_versions,
        )
        # Bộ lọc của request giao với bộ lọc tool, không bị tool ghi đè hay nới rộng.
        allowed = allowed_doc_ids(requested, documents)
        # Phạm vi tool chỉ thu hẹp theo metadata; chọn phiên bản do request quyết định
        scope = (
            None
            if ctx.filters is None
            else allowed_doc_ids(ctx.filters.model_copy(update={"all_versions": True}), documents)
        )
        if scope is not None:
            allowed = scope if allowed is None else allowed & scope
        if allowed is not None:
            requested = requested.model_copy(update={"doc_ids": sorted(allowed)})
        retriever = self.rerank(served[ctx.method])
        hits = retriever.search(args.query, min(args.top_k, ctx.top_k), requested)
        evidence, result, warnings = [], [], []
        for hit in hits:
            c = hit.chunk
            if allowed is not None and c.doc_id not in allowed:
                continue
            doc = documents.get(c.doc_id, {})
            generated = c.chunker == "figure_vlm"
            if generated:
                warnings.append("Mô tả hình do AI sinh, chưa xác minh; không dùng làm số liệu")
            if doc.get("effective_date") is None:
                warnings.append("Không rõ ngày hiệu lực; chỉ biết thời điểm thu thập")
            evidence.append(
                ToolSource(
                    kind="chunk",
                    ref=c.chunk_id,
                    chunk_id=c.chunk_id,
                    doc_id=c.doc_id,
                    title=doc.get("title", c.doc_id),
                    source_uri=doc.get("source_uri", ""),
                    locator=f"trang {c.page_start}" if c.page_start else " > ".join(c.section_path),
                    quote=c.text[:300],
                    page_start=c.page_start,
                    page_end=c.page_end,
                    effective_date=doc.get("effective_date"),
                    retrieved_at=doc.get("retrieved_at"),
                    generated=generated,
                )
            )
            ctx.chunks[c.chunk_id] = hit
            result.append(
                {
                    "rank": hit.rank,
                    "ref": c.chunk_id,
                    "text": c.text,
                    "score": hit.score,
                    "generated": generated,
                }
            )
        return ToolResult(
            status="ok" if result else "no_data",
            result={"hits": result},
            sources=evidence,
            warnings=sorted(set(warnings)),
        )
