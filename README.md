# Car Assistant

[Spec nháp](SPEC.md) · [Thiết kế hệ thống](docs/ARCHITECTURE.md) · [Data contract](docs/DATA-CONTRACT.md)

Trợ lý mua và sử dụng xe (VinFast) dựa trên Agentic RAG. Khởi đầu từ đồ án nhóm 4.1 khóa Agentic RAG (AI20K), nay phát triển riêng.

**Trạng thái:** đã port từ nhóm 4.1 pipeline ingest theo registry (PDF, HTML, Markdown; brochure
VLM, reviewed OCR), agent loop (prompt `configs/prompts/agent.v13.md`) và 7 tool đọc
(`search_docs`, `get_vehicle_info`, `filter_vehicles`, `estimate_on_road_cost`,
`estimate_installment`, `find_location`, `maintenance_schedule`) trên snapshot dữ kiện.
Không có lịch sử hội thoại, UI hay trang admin quản lý phiên bản; API chỉ có `/agent/chat`.
**Bắt đầu từ [Quickstart](docs/QUICKSTART.md).** Gọi retrieval từ code:
[docs/RETRIEVAL.md](docs/RETRIEVAL.md). Chi tiết ingestion: [docs/INGESTION.md](docs/INGESTION.md).

## Stack

Python 3.11 · FastAPI · Supabase (PostgreSQL + pgvector; local qua Docker là tùy chọn, chỉ đổi `DATABASE_URL`) · BM25 tính trong Python · cài dependency bằng `pip install -r requirements.txt`.

## Cấu trúc thư mục

```text
car-assistant/
├── pyproject.toml              # Metadata + config cho ruff, pytest (pythonpath)
├── requirements.txt            # Runtime, pin ==
├── requirements-dev.txt        # + pytest, ruff
├── .python-version
├── .env.example                # Placeholder; copy thành .env
├── docker-compose.yml          # Tùy chọn: Postgres 16 + pgvector local
├── src/                        # Package gốc: from src.core import ...
│   ├── core/                   # Hạ tầng dùng chung, không chứa logic nghiệp vụ
│   │   ├── config.py           # Đọc configs/*.yaml + .env
│   │   ├── logging.py
│   │   └── errors.py
│   ├── domain/                 # Model thuần, không import layer nào khác
│   │   ├── documents.py        # Document, Chunk, Provenance
│   │   └── citations.py
│   ├── ingestion/              # file local → validate → parse → mask PII → chunk → DB (+ embed)
│   │   ├── source_paths.py     # Doc → đường dẫn file nguồn trong data/raw, data/processed
│   │   ├── parsers/, chunkers/, brochure/, figures/
│   │   ├── wiring.py           # build_ingestion: dựng pipeline theo config
│   │   └── pipeline.py
│   ├── retrieval/              # bm25, dense (pgvector), hybrid RRF, rerank, factory.py
│   ├── generation/             # llm/openai_compat.py, prompts.py, citation.py
│   ├── agent/                  # Agent loop: gọi tool, kiểm citation, behavior
│   ├── tools/                  # 7 tool đọc + registry, runtime
│   ├── review/facts.py         # Nạp bundle dữ kiện đã duyệt
│   ├── storage/                # db.py + repositories/ (documents, registry, facts, snapshots...)
│   └── api/                    # FastAPI: routes health, search, agent (/agent/chat)
├── scripts/
│   ├── scrape.py               # CLI thu thập 6 nhóm
│   ├── registry.py             # import / download / status / validity danh mục phiên bản
│   ├── ingest.py               # Ingest phiên bản theo doc_id hoặc --pending
│   ├── tool_data.py            # Dữ kiện bảng → snapshot active
│   ├── ask_agent.py            # Hỏi agent từ terminal
│   └── scape/
│       ├── inputs.py           # Catalog → (Path, Document), chỉ đọc local
│       ├── common/             # HTTP, SourceEntry, catalog atomic
│       │   ├── http.py
│       │   └── catalog.py
│       ├── locators.py         # Địa điểm VinFast
│       ├── vinfastvn.py        # Trang xe
│       ├── brochures.py
│       ├── manuals/            # cli.py, api.py, discovery.py, pdf.py, html.py, storage.py
│       ├── warranty/           # cli.py, schema.py, discovery.py, download.py
│       └── sales/              # cli.py, schema.py, discovery.py, download.py
├── configs/
│   ├── base.yaml               # Chunking, top_k, RRF, rerank, agent
│   └── prompts/agent.v13.md    # Prompt agent có version
├── migrations/versions/        # Alembic migration (thêm khi dựng schema)
├── tests/
│   ├── unit/                   # Cấu trúc giống src/
│   ├── integration/            # Cần DB (Supabase hoặc docker compose)
│   └── fixtures/               # Tài liệu nhỏ, giả lập
└── docs/
```

Quy tắc import (kiểm bằng `tests/unit/test_architecture.py`; `core` dùng được ở mọi nơi; `domain` không import module nào khác; `api` là điểm vào, không giới hạn):

```text
agent ─► tools, generation
tools ─► retrieval, review, storage
review ─► ingestion, storage
ingestion, retrieval ─► storage ─► domain
```

Thư mục liên quan ở cấp repo:

- [data/registry/registry.yaml](data/registry/registry.yaml): danh mục xe, họ tài liệu và phiên bản (checksum ghim) mà ingest và agent dùng; nạp bằng `python -m scripts.registry import`. `data/reviewed/` chứa dữ kiện đã duyệt (phí, thông số, OCR, hiệu lực).
- [data/manifest/brochures.yaml](data/manifest/brochures.yaml): brochure PDF riêng; chạy `python -m scripts.scrape brochures`.
- [data/manifest/manuals.yaml](data/manifest/manuals.yaml): hướng dẫn PDF/HTML; chạy `python -m scripts.scrape manuals collect`.
- [data/manifest/warranty_books.yaml](data/manifest/warranty_books.yaml): sổ bảo hành PDF; chạy `python -m scripts.scrape warranty collect`.
- [data/manifest/sales_policies.yaml](data/manifest/sales_policies.yaml): chính sách bán hàng PDF theo nhóm/năm; chạy `python -m scripts.scrape sales discover` rồi `sales collect`.
- [data/manifest/sources.yaml](data/manifest/sources.yaml): nguồn đã xác minh ngoài các catalog nhóm, gồm ERG VF 3. Tài liệu gốc để trong `data/raw/`, đã gitignore.
- [evals/datasets/](evals/datasets): bộ câu hỏi ≥10 câu/bộ tài liệu, theo schema trong [docs/EVALUATION.md](docs/course/EVALUATION.md).
- [evals/results/](evals/results): kết quả Recall@5/MRR@5 theo commit + config.


Thu thập nguồn ngoài do `scripts/scape/` quản lý: discovery, HTTP/browser, tải file,
ghép HTML thành Markdown và cập nhật catalog. Adapter `scripts/scape/inputs.py`
validate catalog, báo các nguồn chưa sẵn sàng và bàn giao file local cùng `Document`
cho ingestion. `src/ingestion/` không import collector hoặc HTTP client.
`scripts.ingest` chỉ đọc file đã có; tùy chọn `--fetch` đã bỏ. File thiếu cần chạy
collector trước. Cấu trúc raw và các manifest theo nhóm được giữ nguyên.

<a id="setup-sẽ-hoàn-thiện-khi-có-code"></a>

## Setup

```bash
cd car-assistant
python -m venv .venv
.venv\Scripts\activate          # Windows; Linux/macOS: source .venv/bin/activate
pip install -r requirements-dev.txt
copy .env.example .env          # Linux/macOS: cp — điền DATABASE_URL của Supabase
```

Database mặc định là Supabase: bật extension `vector` (Database → Extensions, hoặc `create extension if not exists vector;`), rồi lấy connection string **Session pooler** điền vào `DATABASE_URL`.

Tùy chọn chạy local (offline hoặc test integration): `docker compose up -d`, rồi đổi `DATABASE_URL` sang dòng local trong `.env.example`.

Mọi lệnh chạy từ thư mục gốc repo; code import theo dạng `from src.<module> import ...`:

```bash
python -m alembic upgrade head       # Schema documents, chunks, chunk_embeddings, locations
python -m scripts.ingest --help      # CLI ingestion
uvicorn src.api.main:app --reload   # API: POST /api/v1/agent/chat
python -m pytest tests/unit -q       # Không cần DB
```

Lệnh ingest file, manifest và kiểm thử PostgreSQL nằm trong
[docs/INGESTION.md](docs/INGESTION.md).

## Thu thập dữ liệu

Bốn luồng tài liệu chính thức dùng cùng CLI; xem [hướng dẫn ingestion](docs/INGESTION.md)
và [hướng dẫn dữ liệu](data/README.md):

```bash
python -m scripts.scrape brochures --dry-run
python -m scripts.scrape manuals discover
python -m scripts.scrape manuals collect --dry-run
python -m scripts.scrape warranty discover
python -m scripts.scrape warranty collect --dry-run
python -m scripts.scrape sales discover
python -m scripts.scrape sales collect --dry-run
```

Chạy từ thư mục gốc repo, dùng CLI chung `scripts/scrape.py`. Các module theo nhóm
nằm trong `scripts/scape/`:

```bash
python -m scripts.scrape --help
python -m scripts.scrape locators --help
python -m scripts.scrape locators --city hanoi hcmc
python -m scripts.scrape locators --input data/raw/vinfast_locators/vinfast-locators-2540.json --out data/processed/vinfast_locators
python -m scripts.scrape vinfastvn --help
python -m scripts.scrape vinfastvn --list-urls
python -m scripts.scrape vinfastvn
python -m scripts.scrape vinfastvn https://vinfastvn.vn/vinfast-vf-9/
```

`locators` xuất CSV/JSON theo nhóm địa điểm và provenance; `vinfastvn` xuất nội dung
trang xe thành JSON/Markdown: bảng giá và điều kiện, chương trình khuyến mại, đoạn văn
và bảng thông số (giữ header, đơn vị, cột phiên bản). Ảnh trong mục thông số được giữ
bằng link trong Markdown, chưa OCR. Mặc định raw và kết quả nằm trong
`DATA_DIR/raw/` và `DATA_DIR/processed/`. Thu thập xong chưa tự ingest.

Raw của scraper được chia theo nguồn:

```text
data/raw/
├── vinfastvn/          # HTML và Markdown của trang xe trên vinfastvn.vn
└── vinfast_locators/   # JSON gốc tải từ CDN địa điểm VinFast
```

Nạp locator vào bảng PostgreSQL `locations` bằng CLI riêng; raw được kiểm tra checksum
và chuẩn hóa trước khi upsert, không áp dụng bộ lọc Hà Nội/TP.HCM:

```bash
python -m alembic upgrade head
python -m scripts.ingest_locations --input data/raw/vinfast_locators/vinfast-locators-2540.json --dry-run
python -m scripts.ingest_locations --input data/raw/vinfast_locators/vinfast-locators-2540.json
```

Scraper tạo sidecar `*.meta.json` cạnh file raw; snapshot cũ có thể chỉ định
`--provenance path/to/provenance.json`. Hướng dẫn, schema và quy tắc cập nhật:
[docs/LOCATIONS.md](docs/LOCATIONS.md).

Mỗi URL xe được lưu thành `DATA_DIR/raw/vinfastvn/vinfastvn-<slug>.md`, bên cạnh HTML gốc.
Ví dụ `python -m scripts.scrape vinfastvn https://vinfastvn.vn/vinfast-vf-2/` tạo
`data/raw/vinfastvn/vinfastvn-vinfast-vf-2.md` từ root repo với `DATA_DIR` mặc định.
Terminal in đường dẫn Markdown sau khi lưu. `--out` chỉ đổi thư mục processed;
thư mục raw vẫn theo `DATA_DIR`.

Để crawl toàn bộ trang xe từ terminal VS Code, chạy từ root repo trên Linux/macOS:

```bash
cd car-assistant
source .venv/bin/activate
python -m scripts.scrape vinfastvn
```

Có thể gọi `.venv/bin/python -m scripts.scrape vinfastvn` ngay trong ``
nếu chưa activate môi trường. Trên Windows, dùng cách activate ở phần Setup.

Với `vinfastvn`, không truyền URL sẽ tự lấy danh sách sản phẩm từ
`https://vinfastvn.vn/wp-json/wc/store/v1/products?per_page=100&page=1`, đọc đủ các
trang theo header `X-WP-TotalPages`, lấy trường `permalink`, loại URL trùng rồi cào
từng trang xe. `--list-urls` chỉ in mảng URL dạng JSON và lưu `car_urls.json` trong
thư mục `--out` (mặc định `DATA_DIR/processed/vinfast_cars/`), không tải trang xe.
Truyền URL cụ thể vẫn chỉ cào các URL đó. API và trang xe đều được kiểm tra robots.txt.

Đầu ra mặc định, tính từ root repo:

```text
data/
├── raw/vinfastvn/
│   ├── vinfastvn-vinfast-vf-2.html
│   ├── vinfastvn-vinfast-vf-2.md
│   └── ...                         # Một cặp HTML/Markdown cho mỗi URL xe
└── processed/vinfast_cars/
    ├── car_urls.json                # Danh sách URL khi tự discovery hoặc --list-urls
    ├── vinfast-vf-2/
    │   ├── sections.json            # Metadata, bảng giá, khuyến mại, nội dung, bảng, link ảnh
    │   └── sections.md              # Cùng nội dung với bản Markdown trong raw/vinfastvn/
    └── ...
```

Parser giữ nội dung ngắn và bảng trong vùng sản phẩm, kể cả trang Green chỉ có mục
Tổng Quan với các heading con; loại phần tính phí lăn bánh/trả góp. Ảnh thông số chỉ
được tham chiếu bằng URL, chưa tải thành file ảnh hay OCR. JSON giữ URL nguồn, ngày
tải, checksum HTML và cờ `official_vinfast_domain: false`; giá/thông số cần đối chiếu
nguồn chính thức trước khi sử dụng. Scraper chỉ xuất file, chưa tự thêm nguồn xe
vào manifest hoặc ingest vào database.

CLI nghỉ 2 giây giữa các trang và dừng khi request lỗi/bị chặn hoặc không trích được
nội dung. Những file đã hoàn thành trước đó vẫn được giữ; chạy lại sẽ tải và ghi lại
các trang được chọn.

Trang chủ cũng có các link tương ứng tại selector
`a.woocommerce-LoopProduct-link[href]` trong thẻ sản phẩm. Khi khảo sát ngày
06/11/2026, cả HTML trang chủ và API đều có cùng 15 URL xe. Script dùng API làm
nguồn danh sách; danh sách này phản ánh sản phẩm website đang công bố.

Lần crawl ngày 06/11/2026 đã tải 15/15 trang xe, có 15 HTML và 15 Markdown trong raw.
[Báo cáo kiểm tra lần chạy](data/processed/vinfast_cars/crawl-report.json)
được tổng hợp sau crawl; CLI hiện không tự tạo/cập nhật `crawl-report.json`.
Raw/processed được gitignore nên các kết quả này chỉ có trên máy đã chạy scraper.

## Agent

Luồng dữ liệu đầy đủ ở [Quickstart](docs/QUICKSTART.md). Hỏi agent:

```bash
python -m scripts.ask_agent "VF 3 bảo hành bao lâu?" [--debug]
uvicorn src.api.main:app --reload   # POST /api/v1/agent/chat {"question": "..."}
```

Mỗi câu hỏi độc lập (không lưu lịch sử). Trace mỗi lượt vẫn ghi vào bảng `traces`.
