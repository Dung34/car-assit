# Generation

[README](../README.md) · [Retrieval](RETRIEVAL.md) · [Data contract](DATA-CONTRACT.md)

Dành cho UI/API và Eval: biến câu hỏi + chunk retrieval thành `Answer` có citation (contract mục 5). Cần đã có snapshot theo [Quickstart](QUICKSTART.md).

## Cấu hình LLM

Ba provider dùng chung một client ([`openai_compat.py`](../src/generation/llm/openai_compat.py)) vì đều có endpoint chat tương thích OpenAI. Điền trong `.env`:

| `LLM_PROVIDER` | Base URL | Ví dụ `LLM_MODEL` | Lấy `LLM_API_KEY` |
|---|---|---|---|
| `openrouter` (mặc định) | `https://openrouter.ai/api/v1` | `openai/gpt-4o-mini` | openrouter.ai/keys (dùng chung key embedding được) |
| `openai` | `https://api.openai.com/v1` | `gpt-4o-mini` | platform.openai.com |
| `gemini` | `https://generativelanguage.googleapis.com/v1beta/openai/` | `gemini-2.0-flash` | aistudio.google.com |

Prompt và số chunk đưa vào prompt nằm ở mục `generation` của `configs/base.yaml` (`prompt: prompts/answer.v2.md`, `max_context_chunks: 5`). Sửa prompt thì tạo file version mới, không ghi đè.

## Kiểm tra từ terminal

```bash
python -m scripts.ask "Áp suất lốp trước và sau của xe Theon là bao nhiêu?" --answer
python -m scripts.ask "..." --method bm25 --answer   # Không cần DB/OpenRouter cho retrieval, vẫn cần LLM_*
```

In danh sách chunk như bình thường, rồi `--- <behavior> · <model> · answer.v2 · <ms>`, câu trả lời và từng citation `[n] doc_id · trang …: trích dẫn`.

## Gọi từ code

```python
from src.core.config import get_settings, load_generation_config
from src.generation.answer import answer_question
from src.generation.llm.openai_compat import make_llm
from src.generation.prompts import load_prompt

settings = get_settings()
gen = load_generation_config(settings.config_path)
version, template = load_prompt(gen.prompt)
llm = make_llm(settings)  # Tạo một lần lúc khởi động, như load_retrievers

answer = answer_question(
    question, results,                 # results: list[RetrievedChunk] từ retriever
    llm=llm, template=template, prompt_version=version,
    documents=snapshot.documents,      # load_snapshot(...).documents: title, source_uri cho citation
    max_context_chunks=gen.max_context_chunks,
)
```

Lỗi gọi LLM, thiếu `LLM_*`, hoặc output bị cắt ở `max_tokens` / bị content filter chặn là `LLMError` (`code = "llm_error"`, API trả 502).

## Quy tắc `behavior`

| Điều kiện | `behavior` | `answer` |
|---|---|---|
| `context` rỗng | `abstain` | Câu báo thiếu bằng chứng; **không gọi LLM** |
| LLM trả bắt đầu bằng `CLARIFY:` / `ABSTAIN:` (không phân biệt hoa thường, chịu `**…**`) | `clarify` / `abstain` | Phần sau tiền tố |
| Còn lại, có ít nhất một marker hợp lệ | `answer` | Nguyên văn LLM |
| Còn lại, không có marker hợp lệ | `abstain` | Câu báo thiếu bằng chứng; bản gốc chỉ ghi vào log warning |

- Nhóm marker `[1, 3]`, `[1-3]` được tách thành `[1][3]`, `[1][2][3]` trong `answer`.
- Marker `[n]` ngoài `1..len(context)` bị xóa khỏi `answer` (cùng khoảng trắng phía trước) và ghi warning. Số trong ngoặc từ 3 chữ số trở lên (`[2021]`, `[2021-2023]`) là nội dung, giữ nguyên.
- Mỗi marker một `Citation`, theo thứ tự xuất hiện; `quote` là 300 ký tự đầu của `chunk.text`, không lấy từ LLM.
- `title`, `source_uri` lấy từ `snapshot.documents`; thiếu thì `title = doc_id`, `source_uri = ""`.
