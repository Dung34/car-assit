"""Màn hình Hỏi đáp kiểu hội thoại (như ChatGPT/Gemini): luồng liền mạch, ô nhập ghim đáy."""

from __future__ import annotations

import re
import time
from collections.abc import Iterator

import streamlit as st

from ui.client import ApiClient, ApiError
from ui.components import chunk_card, citation_card

TOPICS = [
    (
        "🔑",
        "Khóa thông minh & khởi động",
        "Chìa khóa, mở yên, tìm xe",
        [
            "Khởi động xe bằng chìa khóa thông minh như thế nào?",
            "Làm sao để mở yên xe?",
        ],
    ),
    (
        "🛵",
        "Tính năng & vận hành",
        "Phím chức năng, pin, lốp xe",
        [
            "Phím tìm xe dùng để làm gì?",
            "Áp suất lốp trước và sau là bao nhiêu kPa?",
        ],
    ),
]


def _stream(text: str) -> Iterator[str]:
    for token in re.findall(r"\S+\s*", text):
        yield token
        time.sleep(0.012)


def _sources(citations: list[dict]) -> None:
    st.markdown("**Nguồn trích dẫn**")
    for citation in citations:
        citation_card(citation)


def _render_assistant(msg: dict, technical: bool, *, stream: bool = False) -> None:
    if msg.get("error"):
        st.error(msg["error"])
        return

    behavior = msg.get("behavior")
    if behavior == "abstain":
        st.warning("Chưa tìm thấy bằng chứng phù hợp")
        text = msg["answer"].removeprefix("ABSTAIN:").strip()
        if stream:
            st.write_stream(_stream(text))
        else:
            st.markdown(text)
    else:
        if behavior == "clarify":
            st.info("Cần bổ sung thông tin")
        elif msg.get("citations"):
            st.success("Đã tìm thấy câu trả lời kèm nguồn")
        else:
            st.warning("Câu trả lời chưa có nguồn trích dẫn")
        text = msg["answer"].removeprefix("CLARIFY:").strip()
        if stream:
            st.write_stream(_stream(text))
        else:
            st.markdown(text)

    if msg["citations"]:
        _sources(msg["citations"])
    if msg["context"]:
        cited = {c["chunk_id"] for c in msg["citations"]}
        with st.expander(f"Xem {len(msg['context'])} đoạn tài liệu đã dùng"):
            for hit in msg["context"]:
                chunk_card(
                    hit,
                    highlight=hit["chunk"]["chunk_id"] in cited,
                    show_technical=technical,
                    nested=True,
                )
    if technical:
        usage = msg["usage"]
        st.caption(
            f"model `{msg['llm_model']}` · prompt `{msg['prompt_version']}` · "
            f"{msg['latency_ms']} ms · tokens {usage['input_tokens']}/{usage['output_tokens']} · "
            f"trace `{msg['trace_id']}`"
        )


def _ask(question: str) -> None:
    st.session_state["pending_question"] = question
    st.rerun()


def _welcome(opts: dict) -> None:
    st.markdown(
        f"""
<div class="hero">
  <div class="hero-badge">🛵 Trợ lý sử dụng xe · VinFast Theon</div>
  <h1 class="hero-title">Hỏi gì về xe máy điện,<br><span>có ngay câu trả lời kèm nguồn.</span></h1>
  <p class="hero-sub">Trả lời dựa trên tài liệu chính hãng, dẫn rõ trang và mục.
  Không có bằng chứng thì nói thẳng, không đoán.</p>
  <div class="hero-stats">
    <div><b>{opts["num_docs"]}</b><span>tài liệu</span></div>
    <div><b>{opts["num_chunks"]}</b><span>đoạn đã lập chỉ mục</span></div>
    <div><b>3</b><span>phương pháp truy xuất</span></div>
  </div>
</div>
""",
        unsafe_allow_html=True,
    )

    cols = st.columns(2)
    for col, (icon, title, desc, questions) in zip(cols, TOPICS, strict=True):
        with col.container(border=True):
            st.markdown(
                f"<div class='topic-head'><span class='topic-icon'>{icon}</span>"
                f"<div><b>{title}</b><div class='topic-desc'>{desc}</div></div></div>",
                unsafe_allow_html=True,
            )
            for q in questions:
                if st.button(f"→  {q}", key=f"sample_{q}", use_container_width=True):
                    _ask(q)

    st.markdown(
        "<div class='hero-foot'>Muốn hỏi về tài liệu của riêng bạn? "
        "Tải lên ở mục <b>📄 Tài liệu</b> ở thanh bên.</div>",
        unsafe_allow_html=True,
    )


def render(client: ApiClient, opts: dict) -> None:
    history: list[dict] = st.session_state.setdefault("chat_history", [])

    typed = st.chat_input("Hỏi bất cứ điều gì về xe…", max_chars=2000)
    question = st.session_state.pop("pending_question", None) or typed

    if not history and not question:
        _welcome(opts)
        return

    for msg in history:
        with st.chat_message("user"):
            st.markdown(msg["question"])
        with st.chat_message("assistant"):
            _render_assistant(msg, opts["technical"])

    if not question:
        return

    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        if not opts["api_ok"]:
            msg = {"question": question, "error": "Chưa kết nối được API. Kiểm tra thanh bên."}
        else:
            try:
                with st.spinner("Đang tìm trong tài liệu…"):
                    msg = client.chat(
                        question,
                        opts["method"],
                        opts["top_k"],
                        opts["doc_ids"],
                        opts["model"],
                        opts["model_year"],
                    )
            except ApiError as exc:
                detail = f" (`{exc.code}`: {exc.detail})" if opts["technical"] else ""
                msg = {"question": question, "error": exc.friendly + detail}
        _render_assistant(msg, opts["technical"], stream=True)
    history.append(msg)
