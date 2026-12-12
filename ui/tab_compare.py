"""Tab So sánh truy xuất: BM25 | Dense | Hybrid RRF cạnh nhau."""

from __future__ import annotations

import streamlit as st

from ui.client import ApiClient, ApiError
from ui.components import METHOD_LABELS, chunk_card

METHODS = ["bm25", "dense", "hybrid_rrf"]
# Đo trên tài liệu Theon: câu có đáp án cho top-1 dense >= 0.52, câu ngoài lề rõ ràng <= 0.4.
# Câu gần chủ đề nhưng không có trong tài liệu (~0.5) không tách được bằng ngưỡng này.
LOW_DENSE_SCORE = 0.5


def render(client: ApiClient, opts: dict) -> None:
    st.markdown("Xem kết quả **riêng** của từng phương pháp truy xuất, chưa qua LLM.")
    with st.form("compare_form"):
        query = st.text_input("Truy vấn", max_chars=2000)
        submitted = st.form_submit_button("Tìm kiếm", type="primary")

    if submitted:
        if not query.strip():
            st.warning("Vui lòng nhập truy vấn.")
        elif not opts["api_ok"]:
            st.error("Chưa kết nối được API. Kiểm tra trạng thái ở thanh bên.")
        else:
            try:
                with st.spinner("Đang tìm…"):
                    st.session_state["compare"] = client.search(
                        query.strip(),
                        METHODS,
                        opts["top_k"],
                        opts["doc_ids"],
                        opts["model"],
                        opts["model_year"],
                    )
            except ApiError as exc:
                st.error(exc.friendly)
                return

    data = st.session_state.get("compare")
    if not data:
        return

    results = data["results"]
    counts: dict[str, int] = {}
    for hits in results.values():
        for h in hits:
            counts[h["chunk"]["chunk_id"]] = counts.get(h["chunk"]["chunk_id"], 0) + 1

    dense = results.get("dense", [])
    if dense and dense[0]["score"] < LOW_DENSE_SCORE:
        st.warning(
            f"Điểm Dense cao nhất chỉ {dense[0]['score']:.2f} (< {LOW_DENSE_SCORE}): "
            "tài liệu có thể không chứa thông tin này, các đoạn bên dưới có thể không liên quan."
        )

    st.caption(f"Truy vấn: “{data['query']}” · ⭐ = đoạn xuất hiện ở ≥2 phương pháp")
    for col, method in zip(st.columns(len(METHODS)), METHODS, strict=True):
        with col:
            st.subheader(METHOD_LABELS[method])
            st.caption(
                f"{len(results.get(method, []))} kết quả · {data['latency_ms'].get(method, 0)} ms"
            )
            hits = results.get(method, [])
            if not hits:
                st.info("Không có kết quả.")
            for hit in hits:
                chunk_card(hit, highlight=counts[hit["chunk"]["chunk_id"]] > 1)

    if st.button("Hỏi trợ lý câu này"):
        st.session_state["pending_question"] = data["query"]
        st.session_state["goto_view"] = "chat"
        st.rerun()
