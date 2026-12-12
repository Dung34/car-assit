"""Hiển thị chunk, citation và badge dùng chung giữa các tab."""

from __future__ import annotations

import streamlit as st

METHOD_LABELS = {"bm25": "BM25", "dense": "Dense", "hybrid_rrf": "Hybrid (RRF)"}
DOC_TYPE_LABELS = {
    "manual": "Hướng dẫn sử dụng",
    "warranty_policy": "Chính sách bảo hành",
    "price_list": "Bảng giá",
    "spec_sheet": "Bảng thông số",
    "maintenance_schedule": "Lịch bảo dưỡng",
    "faq": "FAQ",
}


def location_text(item: dict) -> str:
    """Trang hoặc mục, dùng cho citation: "trang 42" / "trang 42–43" / "An toàn > Lốp"."""
    start, end = item.get("page_start"), item.get("page_end")
    parts = []
    if start is not None:
        parts.append(f"trang {start}" if end in (None, start) else f"trang {start}–{end}")
    if item.get("section_path"):
        parts.append(" > ".join(item["section_path"]))
    return " · ".join(parts) or "—"


def chunk_card(
    hit: dict,
    *,
    highlight: bool = False,
    show_technical: bool = True,
    nested: bool = False,
) -> None:
    """`nested=True` khi đang trong expander: Streamlit cấm expander lồng nhau nên hiện đủ text."""
    chunk = hit["chunk"]
    with st.container(border=True):
        head = f"**#{hit['rank']}** · `{chunk['doc_id']}` · {location_text(chunk)}"
        st.markdown(("⭐ " if highlight else "") + head)
        text = chunk["text"]
        if nested or len(text) <= 280:
            st.write(text)
        else:
            st.write(text[:280] + "…")
            with st.expander("Xem đầy đủ"):
                st.write(text)
        if show_technical:
            st.caption(
                f"score {hit['score']:.4f} · {METHOD_LABELS.get(hit['method'], hit['method'])}"
                f" · `{chunk['chunk_id']}`"
            )


def citation_card(c: dict) -> None:
    with st.container(border=True):
        st.markdown(f"**[{c['marker']}]** {c['title']} · {location_text(c)}")
        st.caption(f"“{c['quote']}”")
        if c["source_uri"].startswith("http"):
            st.markdown(f"[Mở nguồn]({c['source_uri']})")
        else:
            st.caption(f"Nguồn: {c['source_uri']}")
