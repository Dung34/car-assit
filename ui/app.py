"""Streamlit entry. Chạy: streamlit run ui/app.py (cần API đang chạy)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import streamlit as st  # noqa: E402

from src.core.config import get_settings  # noqa: E402
from ui import tab_chat, tab_compare, tab_documents  # noqa: E402
from ui.client import ApiClient  # noqa: E402

st.set_page_config(page_title="Trợ lý mua & dùng xe", page_icon="🚗", layout="wide")

# Người dùng: bong bóng căn phải; trợ lý: không khung, như ChatGPT/Gemini. Cột nội dung gọn giữa.
CSS = """
<style>
.block-container { max-width: 54rem; padding-top: 1.5rem; }
/* Hội thoại: người dùng bong bóng bên phải, trợ lý không khung như ChatGPT/Gemini */
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
    flex-direction: row-reverse; text-align: right;
    background: rgba(37,99,235,.10); border-radius: 1.2rem;
    width: fit-content; max-width: 85%; margin-left: auto;
}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) {
    background: transparent;
}
/* Hero */
.hero { text-align: center; padding: 2.2rem 1rem 1.6rem; margin-bottom: 1.2rem;
    border-radius: 1.5rem;
    background: radial-gradient(120% 140% at 50% 0%, rgba(37,99,235,.16), transparent 60%),
                radial-gradient(90% 90% at 100% 100%, rgba(6,182,212,.12), transparent 60%); }
.hero-badge { display: inline-block; padding: .3rem .9rem; border-radius: 999px;
    font-size: .82rem; font-weight: 600; color: #2563eb;
    background: rgba(37,99,235,.10); border: 1px solid rgba(37,99,235,.25); }
.hero-title { font-size: 2.3rem; line-height: 1.25; font-weight: 800;
    margin: 1rem 0 .6rem; padding: 0; }
.hero-title span { background: linear-gradient(90deg, #2563eb, #06b6d4);
    -webkit-background-clip: text; background-clip: text; color: transparent; }
.hero-sub { max-width: 34rem; margin: 0 auto 1.4rem; opacity: .7; font-size: 1rem; }
.hero-stats { display: flex; justify-content: center; gap: 2.2rem; }
.hero-stats div { display: flex; flex-direction: column; align-items: center; }
.hero-stats b { font-size: 1.5rem; color: #2563eb; }
.hero-stats span { font-size: .78rem; opacity: .65; }
/* Thẻ chủ đề */
.topic-head { display: flex; gap: .75rem; align-items: center; margin-bottom: .4rem; }
.topic-icon { font-size: 1.5rem; width: 2.6rem; height: 2.6rem; display: grid;
    place-items: center; border-radius: .8rem; background: rgba(37,99,235,.10); }
.topic-desc { font-size: .8rem; opacity: .65; }
[data-testid="stVerticalBlockBorderWrapper"] .stButton button {
    justify-content: flex-start; text-align: left; border-radius: .8rem; min-height: 3.4rem;
    border-color: rgba(128,128,128,.25); transition: all .15s;
}
[data-testid="stVerticalBlockBorderWrapper"] .stButton button:hover {
    border-color: #2563eb; color: #2563eb; background: rgba(37,99,235,.06);
    transform: translateX(2px);
}
.hero-foot { text-align: center; font-size: .85rem; opacity: .6; margin-top: 1rem; }
/* Sidebar */
[data-testid="stSidebar"] .block-container, [data-testid="stSidebarContent"] { padding-left: 1rem; }
</style>
"""

VIEWS = {"chat": "💬 Hỏi đáp", "compare": "🔎 So sánh truy xuất", "docs": "📄 Tài liệu"}
DEFAULT_METHOD = "hybrid_rrf"
DEFAULT_TOP_K = 5


@st.cache_resource
def _client(base_url: str) -> ApiClient:
    return ApiClient(base_url)


def _sidebar(client: ApiClient) -> tuple[str, dict]:
    with st.sidebar:
        st.title("🚗 Trợ lý xe VinFast")
        if st.button("＋ Cuộc trò chuyện mới", use_container_width=True, type="primary"):
            st.session_state["chat_history"] = []
            st.session_state["view"] = "chat"
            st.rerun()

        view = st.radio(
            "Điều hướng",
            list(VIEWS),
            format_func=VIEWS.get,
            key="view",
            label_visibility="collapsed",
        )

        api_ok = client.health()
        st.caption("API: " + ("🟢 hoạt động" if api_ok else "🔴 không kết nối"))
        if not api_ok:
            st.caption("Khởi động API: `uvicorn src.api.main:app` rồi tải lại trang.")

        docs = []
        if api_ok:
            try:
                docs = client.documents()
            except Exception:
                docs = []
    return view, {
        "api_ok": api_ok,
        "doc_ids": None,
        "model": None,
        "model_year": None,
        "method": DEFAULT_METHOD,
        "top_k": DEFAULT_TOP_K,
        "technical": False,
        "num_docs": len(docs),
        "num_chunks": sum(d["num_chunks"] for d in docs),
    }


def main() -> None:
    st.markdown(CSS, unsafe_allow_html=True)
    goto = st.session_state.pop("goto_view", None)
    if goto:
        st.session_state["view"] = goto
    client = _client(get_settings().api_base_url)
    view, opts = _sidebar(client)
    # Chat ở cấp trang (không trong st.tabs) để ô nhập ghim ở đáy như ChatGPT.
    if view == "chat":
        tab_chat.render(client, opts)
    elif view == "compare":
        tab_compare.render(client, opts)
    else:
        tab_documents.render(client, opts)


main()
