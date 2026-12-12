# Ingest locator vào PostgreSQL

Chạy các lệnh từ thư mục gốc repo, với Python trong `.venv`.

Pipeline dùng bảng `locations` riêng: JSON raw → chuẩn hóa → kiểm tra → upsert.
Nó không tạo document/chunk/embedding và không gọi API chi tiết từng địa điểm.

## Chuẩn bị database

Điền `DATABASE_URL` trong `.env` theo database pipeline của bạn. Với PostgreSQL local
trong Docker Compose của repo:

```dotenv
DATABASE_URL=postgresql+psycopg://carassist:carassist@localhost:5432/carassist
```

```bash
docker compose up -d db
python -m alembic upgrade head
```

Migration `locations_v1` nối sau `0002`, thêm bảng và GIN index cho `type_codes`.
Không tự tạo schema bằng `metadata.create_all()` khi chạy CLI.

## Nguồn đầu vào

```bash
python -m scripts.scrape locators
```

Scraper lưu toàn bộ JSON CDN trong `DATA_DIR/raw/vinfast_locators/`, kèm sidecar
`vinfast-locators-<generation>.meta.json`: URL, số dòng, checksum SHA256 và ngày tải
có timezone. Tên raw được in trong terminal. Nếu nguồn trả gzip thật, bytes nén được
giữ nguyên trong `.json.gz`; checksum là của đúng file raw này.

Các CSV/JSON bốn nhóm của scraper vẫn là đầu ra lọc Hà Nội/TP.HCM. CLI ingestion đọc
raw đầy đủ, không gọi bước phân loại thành phố và không áp dụng bộ lọc địa giới.

Với snapshot cũ chưa có sidecar, dùng `--provenance` trỏ tới `provenance.json` của lần
tải đó. Không lấy thời điểm ingest hay mtime file để thay ngày thu thập. Metadata
cần có `source`, `source_rows`, `checksum_sha256`, `retrieved_at`.

## Kiểm tra và nạp dữ liệu

Ví dụ với snapshot đã tải trong workspace:

```bash
python -m scripts.ingest_locations --input data/raw/vinfast_locators/vinfast-locators-2540.json --dry-run
python -m scripts.ingest_locations --input data/raw/vinfast_locators/vinfast-locators-2540.json
```

Thay generation/tên file theo lần tải thực tế. Có thể dùng `.json.gz`. `--dry-run`
không kết nối database; nó kiểm tra file và xuất artifacts. `--out PATH` đổi thư mục
chứa các lần chạy (mặc định `DATA_DIR/processed/vinfast_locators/ingest/`).

```text
processed/vinfast_locators/ingest/<run_id>/
├── normalized.jsonl
├── rejected.jsonl
└── report.json
```

Report ghi source/hash/ngày tải, phiên bản normalizer, số bản ghi accepted, số dòng
trùng và rejected, số cần review cùng lý do. Nạp DB thêm số inserted, updated,
unchanged và stale. `needs_review` là tập con của accepted. Những bản ghi thiếu ID,
tên, chứa NUL hoặc trùng ID nhưng nội dung mâu thuẫn đi vào rejected. Lỗi checksum,
JSON hay số dòng nguồn làm dừng trước khi ghi DB. Nếu tất cả dòng bị từ chối, CLI vẫn
xuất báo cáo/rejected và trả exit code 1. Khi chỉ một phần bị từ chối, các bản ghi
accepted được nạp với trạng thái `stored_with_rejections`.

## Quy tắc lưu trữ

- Một dòng theo `(source='vinfast_locator', entity_id)`, giữ ID nội bộ khi cập nhật.
- `multiple_type` được giữ đủ trong `type_codes`, loại mã trùng và sắp xếp ổn định.
  Danh mục 10 mã dùng chung với scraper, trong `src/domain/locations.py`.
- Tọa độ được kiểm tra theo phạm vi Việt Nam. Cặp đảo lat/lng được sửa và gắn cờ;
  không hợp lệ thì cả cặp là NULL, nhưng tên/địa chỉ/liên hệ vẫn được lưu.
- Hotline giữ dạng chuỗi. Boolean chỉ chuyển các giá trị rõ ràng true/false/1/0;
  trạng thái chưa rõ giữ NULL và ghi vấn đề nếu giá trị nguồn không hợp lệ.
- Giờ bán hàng/dịch vụ, nghỉ trưa nếu có được giữ riêng trong `hours`. Trường thiếu
  không được hiểu là 24/7. Khác biệt với dữ liệu CRM làm bật `needs_review`.
- Giữ mã hành chính gốc trong `source_admin_codes`, chưa suy ra địa giới chuẩn.
  Chất lượng địa giới không nằm trong phạm vi kiểm tra của normalizer v1.
- `attributes` giữ mã cửa hàng, loại chính, đường dẫn, cờ dịch vụ và dấu vết nguồn.
  `raw_payload` giữ riêng JSON gốc của từng địa điểm để đối chiếu.
- `content_hash` tính từ các trường đã chuẩn hóa, không gồm thời gian thu thập,
  dấu vết snapshot và toàn bộ raw. Bản ghi không đổi nội dung vẫn cập nhật metadata
  quan sát; số `unchanged` không có nghĩa là chưa từng thấy bản ghi ở lần này.
- Không để snapshot có ngày tải cũ hơn ghi đè bản mới. Nếu cả hai có ngày sửa nguồn,
  bản có ngày sửa cũ hơn cũng được bỏ qua và đếm là `stale`.
- Toàn bộ batch 500 dòng nằm trong một transaction. Imports cùng nguồn dùng khóa
  transaction để tránh chạy đồng thời tạo trùng và đếm sai. Lỗi DB rollback toàn bộ
  đợt ghi, report có trạng thái `database_error`; CLI không in credentials.
- Không tự xóa hoặc đánh dấu inactive vì một bản ghi vắng trong lần import.

Đây là bảng dữ liệu hiện hành, chưa phải lịch sử từng phiên bản. JSON raw và báo cáo
được giữ trên đĩa. Bộ ingest hiện không tự gọi `get-locator/{id}` hoặc hợp nhất nhiều
snapshot có mức độ chi tiết khác nhau; cần thiết kế quy tắc enrichment riêng khi thêm
luồng cập nhật chi tiết, để tránh mất dữ liệu do nguồn sau cung cấp ít trường hơn.

## Tra cứu

Ví dụ các checkbox showroom ô tô, showroom xe máy, trạm sạc xe máy và tủ đổi pin:

```sql
SELECT id, entity_id, name, address, type_codes, hotline, hours
FROM locations
WHERE type_codes && ARRAY['2471', '2472', '2445', '5841'];
```

Một địa điểm có nhiều loại vẫn chỉ trả một dòng. Có thể kiểm tra số liệu theo từng mã:

```sql
SELECT code, count(*)
FROM locations CROSS JOIN LATERAL unnest(type_codes) AS types(code)
GROUP BY code ORDER BY code;
```

## Kiểm chứng

```bash
python -m pytest tests/unit/test_locations.py tests/unit/test_scrapers.py -q
```

Integration tests dùng schema tạm trên PostgreSQL local, không xóa dữ liệu app:

```bash
TEST_DATABASE_URL=postgresql+psycopg://carassist:carassist@localhost:5432/carassist python -m pytest tests/integration/test_locations_postgres.py -q
```

Tests kiểm tra migration lên/xuống, giữ ID khi cập nhật, chạy lại không tăng số dòng,
chặn snapshot cũ, lọc nhiều loại, ghi đồng thời và rollback khi batch thứ hai lỗi.
