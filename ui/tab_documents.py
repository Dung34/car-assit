"""Tab Tài liệu: upload + metadata + danh sách tài liệu đã nạp."""

from __future__ import annotations

import streamlit as st

from ui.client import ApiClient, ApiError
from ui.components import DOC_TYPE_LABELS

STATUS_BADGE = {
    "indexed": ("success", "Đã nạp thành công"),
    "duplicate": ("warning", "Tài liệu đã có, không thêm đoạn mới"),
    "failed": ("error", "Nạp thất bại"),
}


def render(client: ApiClient, opts: dict) -> None:
    st.subheader("Tải tài liệu lên")
    with st.form("upload_form", clear_on_submit=False):
        file = st.file_uploader("Chọn file PDF hoặc Markdown", type=["pdf", "md"])
        c1, c2 = st.columns(2)
        doc_type = c1.selectbox(
            "Loại tài liệu", list(DOC_TYPE_LABELS), format_func=DOC_TYPE_LABELS.get
        )
        language = c2.selectbox("Ngôn ngữ", ["vi", "en"])
        title = c1.text_input("Tiêu đề (mặc định: tên file)")
        model = c2.text_input("Mẫu xe (vd. VF 8)")
        year = c1.number_input(
            "Đời xe", min_value=0, max_value=2100, value=0, step=1, help="0 = không xác định"
        )
        eff = c2.date_input("Ngày hiệu lực", value=None)
        submitted = st.form_submit_button("Tải lên và nạp", type="primary")

    if submitted:
        if file is None:
            st.warning("Vui lòng chọn file.")
        elif not opts["api_ok"]:
            st.error("Chưa kết nối được API. Kiểm tra trạng thái ở thanh bên.")
        else:
            fields = {
                "doc_type": doc_type,
                "language": language,
                "title": title,
                "model": model,
                "model_year": str(int(year)) if year else "",
                "effective_date": eff.isoformat() if eff else "",
            }
            try:
                with st.spinner("Đang đọc, chia đoạn và lập chỉ mục…"):
                    res = client.ingest(file.name, file.getvalue(), fields)
            except ApiError as exc:
                st.error(exc.friendly)
            else:
                kind, label = STATUS_BADGE[res["status"]]
                getattr(st, kind)(
                    f"{label}: `{res['doc_id']}` · {res['num_pages']} trang/mục · "
                    f"{res['num_chunks']} đoạn"
                )
                for w in res["warnings"]:
                    st.caption(f"⚠️ {w}")

    st.subheader("Tài liệu hiện có")
    if not opts["api_ok"]:
        st.info("Chưa có kết nối API.")
        return
    try:
        docs = client.documents()
    except ApiError as exc:
        st.error(exc.friendly)
        return
    if not docs:
        st.info("Chưa có tài liệu nào. Hãy tải lên file đầu tiên ở trên.")
        return
    st.dataframe(
        [
            {
                "Mã": d["doc_id"],
                "Tiêu đề": d["title"],
                "Loại": DOC_TYPE_LABELS.get(d["doc_type"], d["doc_type"]),
                "Mẫu xe": d["model"] or "—",
                "Đời": str(d["model_year"] or "—"),
                "Số đoạn": d["num_chunks"],
            }
            for d in docs
        ],
        use_container_width=True,
        hide_index=True,
    )
