# Mô hình dữ liệu đích

[Kiến trúc](../ARCHITECTURE.md) · [Data contract v1](../DATA-CONTRACT.md) · [Agent & tools](AGENT-TOOLS.md) · [Review & cập nhật](REVIEW-AND-UPDATES.md) · [Vận hành](OPERATIONS.md) · [ERD Mermaid](DIAGRAMS.md#6-thiết-kế-database)

**Status:** `Proposed` · Ngày: 2026-11-08

Mô tả toàn bộ dữ liệu của hệ thống lúc cuối tuần 5. Các bảng tuần 1 giữ nguyên như [DATA-CONTRACT §3.4](../DATA-CONTRACT.md); tài liệu này mô tả phần mở rộng và cách các bảng ghép với nhau. Nguồn sự thật cuối cùng vẫn là code trong `src/domain/` và migration.

---

## 1. Tổng quan

```text
                        ┌──────────────┐
                        │  snapshots   │ đúng 1 bản is_active
                        └──────┬───────┘
                               │ 1-n
                      ┌────────▼──────────┐
                      │snapshot_documents │ (snapshot_id, doc_id)
                      └────────┬──────────┘
                               │ n-1
┌──────────┐  1-n   ┌──────────▼──────────┐   1-n   ┌─────────┐ 1-n ┌──────────────────┐
│  assets  │◄───────│      documents      │────────►│ chunks  │────►│ chunk_embeddings │
└──────────┘        │ doc_id = 1 phiên bản│         └─────────┘     └──────────────────┘
                    │ doc_family nhóm các │
                    │ phiên bản           │──1-n──► bảng có cấu trúc (mỗi dòng có doc_id)
                    └──────────┬──────────┘          vehicle_versions · prices · specs · fixed_fees ·
                               │                     locations
                      ┌────────▼──────────┐          (chờ nguồn: fee_rules, warranty_*, maintenance_items)
                      │  source_checks    │ theo source_uri
                      └───────────────────┘

review_items 1-n review_revisions · review_items 1-n audit_log · traces (độc lập, tham chiếu snapshot_id)
alerts (độc lập)
```

Nguyên tắc:

1. **Mọi dữ liệu nghiệp vụ gắn với một `doc_id`.** Dòng giá, quy tắc bảo hành hay địa điểm đều trỏ về tài liệu nguồn đã ingest. Không có số liệu nào "trôi nổi" không truy được nguồn.
2. **Không sửa tại chỗ dữ liệu nguồn.** Phiên bản mới là `doc_id` mới. Dữ liệu cũ chỉ bị ẩn khỏi truy vấn khi không còn thuộc snapshot active.
3. **Không lưu thứ suy ra được.** `effective_until`, "bản hiện hành" được tính lúc truy vấn.

---

## 2. Định danh

Bổ sung cho [DATA-CONTRACT §2](../DATA-CONTRACT.md):

| ID | Định dạng | Ví dụ | Ghi chú |
|---|---|---|---|
| `doc_family` | `<model>-<doc_type>-<lang>` hoặc `<scope>-<doc_type>` | `vf9-car-page-vi`, `vn-locations` | Khóa logic qua các phiên bản |
| `doc_id` | `<doc_family>-<version_slug>` | `vf9-car-page-vi-2026-10-11` (theo ngày sửa trang), `vn-locations-2529` (theo `generation` của CDN) | Mỗi phiên bản một ID. Tài liệu tuần 1 giữ ID cũ, `doc_family` = `doc_id` |
| `asset_id` | `<doc_id>#img-<page>-<n>` | `vinfast-theon-2021-manual-vi#img-034-01` | Ảnh trích từ tài liệu |
| `row_id` (bảng có cấu trúc) | `<doc_id>#<table>#<seq:05d>` | `vf9-car-page-vi-2026-10-11#prices#00001` | Tất định → citation dòng bảng ổn định |
| `review_id` | `rv-<YYYYMMDD>-<6 hex>` | `rv-20261120-a1b2c3` | Hiển thị cho người dùng ("yêu cầu #…") |
| Citation dòng bảng | `table:<table>/<row_id>` | `table:prices/vf9-car-page-vi-2026-10-11#prices#00001` | Dùng trong `Citation.chunk_id` khi bằng chứng là dòng bảng |

---

## 3. Bảng nguồn

### 3.1 `documents` — mở rộng

```sql
alter table documents
  add column doc_family     text,          -- null → backfill = doc_id
  add column source_tier    text not null default 'official'
      check (source_tier in ('official', 'secondary', 'synthetic', 'generated')),
  add column content_origin text not null default 'source'
      check (content_origin in ('source', 'generated', 'approved_generated')),
  add column quality_status text not null default 'pending'
      check (quality_status in ('pending', 'passed', 'failed', 'needs_review')),
  add column quality_report jsonb not null default '{}',
  add column supersedes     text references documents(doc_id),  -- chỉ để hiển thị diff
  add column ingested_at    timestamptz not null default now();
create index on documents (doc_family, effective_date);
```

| Cột | Ý nghĩa |
|---|---|
| `source_tier` | `official`: kênh của hãng / văn bản nhà nước. `secondary`: trang phụ (vinfastvn.vn). `synthetic`: dữ liệu cài lỗi để test. `generated`: nội dung hệ thống sinh |
| `content_origin` | Phân biệt nguồn với nội dung LLM sinh; mô tả ảnh là `generated` dù nằm trong tài liệu `source` (đặt ở cấp chunk, §3.2) |
| `quality_status` | Chỉ `passed` mới được đưa vào snapshot |
| `quality_report` | Kết quả validate: số trang rỗng, lỗi đơn vị, PII đã mask (đếm, không lưu giá trị), cảnh báo near-duplicate |
| `effective_date` | Đã có. `null` = nguồn không ghi; tài liệu `null` coi như hiệu lực từ `retrieved_at` khi chọn bản hiện hành, và câu trả lời phải nói "không rõ ngày hiệu lực" |

### 3.2 `chunks` — mở rộng

```sql
alter table chunks
  add column content_origin text not null default 'source',
  add column chunk_kind     text not null default 'text'
      check (chunk_kind in ('text', 'table_summary', 'table_rows', 'image_caption')),
  add column asset_id       text references assets(asset_id),
  add column table_ref      text;      -- tên bảng có cấu trúc khi chunk_kind = table_*
```

- `table_summary`: một chunk mô tả bảng (tên bảng, cột, đơn vị, ngày hiệu lực) để `search_docs` tìm thấy bảng.
- `table_rows`: nhóm ≤20 dòng, **lặp lại header** ở mỗi chunk, giữ đơn vị và chú thích.
- `image_caption`: mô tả ảnh do LLM sinh, `content_origin = 'generated'`, trỏ `asset_id`.

### 3.3 `assets`

```sql
create table assets (
  asset_id      text primary key,
  doc_id        text not null references documents(doc_id) on delete cascade,
  page          int,
  kind          text not null check (kind in ('warning_light', 'diagram', 'infographic', 'photo')),
  storage_path  text not null,          -- data/raw/assets/<asset_id>.png (gitignore)
  checksum_sha256 char(64) not null,
  caption_model text,                   -- model sinh mô tả
  caption_status text not null default 'generated'
      check (caption_status in ('generated', 'approved', 'rejected'))
);
```

### 3.4 `chunk_embeddings`

Không đổi. Đổi embedding model = thêm dòng với `embedding_model` khác, không ghi đè.

---

## 4. Bảng có cấu trúc

Mỗi bảng dưới đây ghi rõ **nguồn hiện có**. Bảng chưa có nguồn vẫn được thiết kế để tool có chỗ đọc, nhưng chỉ tạo migration khi đã thu thập được nguồn (quy tắc CLAUDE.md).

| Bảng | Nguồn hiện có | Trạng thái |
|---|---|---|
| `locations` | CDN locator VinFast (`scripts/scrape_locators.py`), bản `locators-2529`, 70.116 điểm toàn quốc; script lọc Hà Nội + TP.HCM | Có dữ liệu |
| `vehicle_versions`, `prices`, `specs` | Trang xe vinfastvn.vn (`scripts/scrape_vinfastvn.py`, nguồn `secondary`); hiện có VF 9 | Có dữ liệu cho 1 mẫu |
| `fixed_fees` | Cùng trang xe: phí đường bộ 1 năm, TNDS 1 năm, đăng kiểm | Có dữ liệu cho 1 mẫu, nguồn `secondary` |
| `fee_rules` (lệ phí trước bạ, biển số theo tỉnh) | **Chưa có.** Widget "Tính phí lăn bánh" trên trang xe chưa được cào; chưa có văn bản nhà nước | Chờ nguồn |
| `warranty_rules`, `warranty_exclusions` | **Chưa có.** Trang VF 9 ghi hai mức mâu thuẫn (7 năm / 160.000 km và 10 năm / 200.000 km) nên không dùng làm nguồn | Chờ chính sách chính thức |
| `maintenance_items` | **Chưa có** | Chờ lịch bảo dưỡng chính thức |

Cột chung cho mọi bảng dưới đây (không lặp lại trong từng DDL):

```sql
  row_id          text primary key,                         -- §2
  doc_id          text not null references documents(doc_id) on delete cascade,
  source_locator  text not null,   -- "bảng giá, dòng 2" | "infographic thông số" | "locator entity 28703"
  from_image      boolean not null default false,  -- giá trị đọc từ ảnh / infographic, không có trong phần chữ
  verified        boolean not null default false   -- true khi nguồn official hoặc đã duyệt
```

Hiệu lực của một dòng = hiệu lực của tài liệu chứa nó. Không có cột ngày trên từng dòng; muốn đổi giá thì ingest trang / bảng giá phiên bản mới.

### 4.1 `vehicle_versions`

Phiên bản xe định danh theo **tên trên nguồn**. Nguồn hiện có không ghi đời xe (model year), nên bảng không có cột này; nếu sau này nguồn chính thức có thì thêm bằng migration riêng.

```sql
create table vehicle_versions (
  <cột chung>,
  version_key  text not null,       -- 'vf9-eco-catl' — slug từ tên nguồn, ổn định qua các phiên bản tài liệu
  model        text not null,       -- 'VF 9'
  version_name text not null,       -- 'Vinfast VF 9 Eco (Pin CATL)' — giữ nguyên chữ của nguồn
  segment      text,                -- 'SUV điện hạng E' — chữ của nguồn, không chuẩn hóa thành enum
  seat_options int[] not null default '{}',   -- Eco: {7}; Plus: {6,7}
  unique (doc_id, version_key)
);
```

Hãng pin (CATL) nằm trong tên phiên bản và được giữ nguyên trong `version_name`; không suy ra thành lựa chọn thuê / mua pin.

### 4.2 `prices`

```sql
create table prices (
  <cột chung>,
  version_key     text not null,
  list_price_vnd  bigint not null check (list_price_vnd > 0),   -- cột "Giá gốc"
  promo_price_vnd bigint,           -- cột "Giá ưu đãi"; nguồn ghi "mang tính chất tham khảo"
  vat_included    boolean,          -- từ ghi chú dưới bảng ("Giá trên đã bao gồm VAT"); null nếu không ghi
  notes           text[] not null default '{}'  -- "Giá xe chưa bao gồm các tuỳ chọn", "Màu nâng cao + 12.000.000 VNĐ"
);
```

Ví dụ từ dữ liệu đã cào (vinfastvn.vn, trang sửa lần cuối 2026-10-11):

| `version_key` | `list_price_vnd` | `promo_price_vnd` |
|---|---:|---:|
| `vf9-eco-catl` | 1.348.000.000 | 1.226.680.000 |
| `vf9-plus-catl` | 1.529.000.000 | 1.391.390.000 |

Khuyến mãi (miễn trước bạ, giảm %, sạc miễn phí…) **không** lưu vào `prices` hay `fee_rules`; đó là văn bản chương trình bán hàng của trang, lưu thành chunk để `search_docs` trích dẫn kèm tên nguồn.

### 4.3 `specs`

Dạng dài vì mỗi mẫu có bộ thuộc tính khác nhau và mỗi giá trị cần đơn vị riêng. Thông số có hai cấp:

- **Cấp mẫu** (`version_key` null): áp dụng mọi phiên bản — kích thước, động cơ, sạc, túi khí, ADAS.
- **Cấp phiên bản**: khác nhau giữa phiên bản — quãng đường WLTP, mâm, khoảng sáng gầm, trọng lượng.

```sql
create table specs (
  <cột chung>,
  model       text not null,
  version_key text,                -- null = áp dụng mọi phiên bản của mẫu
  attribute   text not null,       -- khóa chuẩn, vd. range_wltp_km, length_mm, wheelbase_mm,
                                   -- max_power_kw, max_torque_nm, dc_10_70_min, airbags, adas
  variant     text,                -- biến thể trong phiên bản, vd. '6_seats' / '7_seats' cho trọng lượng
  value_num   numeric,
  value_list  text[],              -- thuộc tính dạng danh sách: adas, safety, drive_modes
  value_text  text,
  unit        text,                -- đơn vị chuẩn sau quy đổi
  raw_value   text not null,       -- giữ nguyên chuỗi gốc để đối chiếu
  check (num_nonnulls(value_num, value_list, value_text) = 1)
);
```

Ví dụ VF 9 từ dữ liệu đã cào:

| `version_key` | `attribute` | Giá trị | `from_image` |
|---|---|---|---|
| null | `length_mm` | 5119 | false |
| null | `max_power_kw` | 300 | false |
| null | `dc_10_70_min` | 35 | false |
| `vf9-eco-catl` | `range_wltp_km` | 626 | false |
| `vf9-plus-catl` | `range_wltp_km` | 602 | false |
| `vf9-plus-catl` | `curb_weight_kg` (`variant` = `7_seats`) | 2968 | false |
| `vf9-plus-catl` | `wheel_inch` | 21 | true |

Danh sách `attribute` hợp lệ và đơn vị chuẩn khai báo **một chỗ** trong `src/domain/structured.py`, mở rộng dần theo dữ liệu thật. Giá trị mâu thuẫn trên cùng nguồn (vd. dung lượng pin VF 9: 92 kWh ở mô tả meta, 123 kWh ở thân bài) **không** ghi vào `specs`; chúng tạo `review_items(kind=data_conflict)` cho tới khi có nguồn chính thức.

### 4.4 `fixed_fees`

Phí cố định ghi trên trang xe, không phụ thuộc tỉnh:

```sql
create table fixed_fees (
  <cột chung>,
  model       text not null,
  fee_type    text not null check (fee_type in (
                'road_maintenance_fee_1y',  -- phí sử dụng đường bộ 1 năm
                'compulsory_insurance_1y',  -- bảo hiểm TNDS bắt buộc 1 năm
                'inspection_fee')),         -- phí đăng kiểm
  amount_vnd  bigint not null
);
```

VF 9 trên vinfastvn.vn: đường bộ 1.560.000, TNDS 873.400, đăng kiểm 140.000.

### 4.5 `fee_rules` — chờ nguồn

Lệ phí trước bạ và lệ phí biển số phụ thuộc tỉnh, loại xe và thời điểm; hiện **chưa có nguồn**. Thiết kế dự kiến khi có nguồn:

```sql
create table fee_rules (
  <cột chung>,
  fee_type   text not null check (fee_type in ('registration_tax', 'plate_fee')),
  region     text not null,      -- mã tỉnh hoặc nhóm khu vực theo văn bản; '*' = toàn quốc
  calc       text not null check (calc in ('rate_of_price', 'fixed_vnd')),
  rate       numeric,
  amount_vnd bigint,
  condition  text not null default ''
);
```

Không hardcode mức thuế phí trong code. Khi chưa có `fee_rules`, `estimate_on_road_cost` chỉ cộng giá xe + `fixed_fees` và ghi rõ "chưa gồm lệ phí trước bạ và biển số" ([AGENT-TOOLS §4.4](AGENT-TOOLS.md#44-estimate_on_road_cost)).

### 4.6 `warranty_rules`, `warranty_exclusions`, `component_aliases` — chờ nguồn

Cần chính sách bảo hành chính thức của hãng. Cột cụ thể (nhóm linh kiện, thời hạn, km, điều khoản loại trừ) chốt theo cấu trúc của văn bản khi có. Dự kiến:

```sql
create table warranty_rules (
  <cột chung>,
  model           text not null,
  component_group text not null,   -- theo cách văn bản chia nhóm
  max_months      int,
  max_km          int,
  limit_logic     text not null default 'whichever_first'
      check (limit_logic in ('whichever_first', 'months_only', 'km_only')),
  clause_ref      text not null,
  clause_text     text not null    -- trích nguyên văn, ≤600 ký tự
);

create table warranty_exclusions (
  <cột chung>,
  model           text not null,
  component_group text,            -- null = áp dụng mọi nhóm
  condition_key   text not null,
  clause_ref      text not null,
  clause_text     text not null
);

create table component_aliases (     -- cách gọi của người dùng → component_group
  alias           text primary key,
  component_group text not null
);
```

`component_aliases` do team soạn sau khi có danh sách nhóm linh kiện thật từ chính sách; commit trong `data/reference/component_aliases.csv`.

### 4.7 `maintenance_items` — chờ nguồn

Cần lịch bảo dưỡng chính thức. Dự kiến:

```sql
create table maintenance_items (
  <cột chung>,
  model           text not null,
  interval_km     int,             -- null nếu chỉ theo tháng
  interval_months int,             -- null nếu chỉ theo km
  first_at_km     int,             -- mốc đầu khác chu kỳ, nếu lịch có
  item            text not null,   -- chữ của nguồn
  action          text not null,   -- chữ của nguồn (kiểm tra, thay thế, …)
  check (interval_km is not null or interval_months is not null)
);
```

### 4.8 `locations`

Khớp với output của `scripts/scrape_locators.py`. Mỗi lần tải locator là một tài liệu `vn-locations-<generation>` (vd. `vn-locations-2529`).

```sql
create table locations (
  <cột chung>,
  entity_id        text not null,   -- id điểm trong nguồn
  kind             text not null check (kind in ('showroom', 'workshop', 'charging', 'battery_swap')),
  vehicle_segment  text not null check (vehicle_segment in
                     ('car', 'escooter', 'car_partner', 'bus', 'gsm', 'battery_swap')),
  name             text not null,
  address          text not null,
  city             text not null check (city in ('hanoi', 'hcmc')),  -- slug theo script
  match_basis      text not null,   -- căn cứ suy ra thành phố: 'id+geo', 'geo_over_id', 'id_only', …
  needs_review     boolean not null default false,
  lat              double precision,
  lng              double precision,
  hotline          text,
  open_time_sales  text, close_time_sales text,       -- chỉ ~1.200 điểm (showroom/xưởng) có
  open_time_service text, close_time_service text,
  access_type      text,            -- trạm sạc: 'Public' | 'Restricted'
  parking_fee      boolean,         -- trạm sạc: có thu phí gửi xe
  charging_status  text,            -- ACTIVE | BUSY | INACTIVE | UNAVAILABLE | OUTOFSERVICE — tại retrieved_at
  unique (doc_id, entity_id, kind, vehicle_segment)
);
create index on locations (kind, vehicle_segment, city);
```

Ánh xạ từ nguồn (mã `multiple_type` → `kind` + `vehicle_segment`), theo `GROUPS` trong script:

| Mã | Tên trong nguồn | `kind` | `vehicle_segment` |
|---|---|---|---|
| 2471 | Showroom Ô tô | showroom | car |
| 2472 | Showroom Xe máy điện | showroom | escooter |
| 2473 | Xưởng dịch vụ Ô tô | workshop | car |
| 2474 | (xưởng xe máy điện) | workshop | escooter |
| 2479 | Xưởng dịch vụ Ô tô - Đối Tác | workshop | car_partner |
| 2480 | (xưởng xe buýt) | workshop | bus |
| 2481 | Xưởng dịch vụ GSM | workshop | gsm |
| 2444 | Trạm sạc ô tô điện | charging | car |
| 2445 | Trạm sạc xe máy điện | charging | escooter |
| 5841 | Tủ đổi pin | battery_swap | battery_swap |

Ghi chú từ dữ liệu `locators-2529`:

- 1.024 điểm có nhiều mã (vd. showroom + xưởng cùng địa chỉ) → một dòng cho mỗi (`kind`, `vehicle_segment`), cùng `entity_id`.
- Phạm vi hiện tại chỉ Hà Nội và TP.HCM: showroom 331, xưởng 424, trạm sạc 6.519, tủ đổi pin 10.733 điểm.
- **Không có** số cổng sạc hay công suất trong nguồn; không được trả lời các thông tin này.
- `charging_status` là trạng thái lúc tải. Câu trả lời chỉ được nói "trạng thái ghi nhận lúc <retrieved_at>", không được nói "đang trống / đang hoạt động".
- Các trường nội bộ của nguồn (`store_type`, `store_model`, `dong_son`, `party_id`, `incident_data_attributes`, …) không nạp vì chưa rõ nghĩa và không có tool dùng.

---

## 5. Pipeline ingestion đích

```text
nguồn (manifest | upload | scraper | source watch)
  │
  ▼
fetch ─► parse ─► validate ─► dedup ─► mask PII ─► units ─► chunk + extract tables ─► store ─► (snapshot ứng viên)
```

| Bước | Module | Đầu ra | Khi lỗi |
|---|---|---|---|
| fetch | `fetchers/http.py` [Có] | file trong `raw/`, checksum | Dừng, không vượt chặn (robots, 403) |
| parse | `parsers/{pdf,markdown,html,table,image}.py` | `ParsedDocument` + bảng thô + ảnh | `quality_status=failed`, ghi lý do |
| validate | `validate.py` [Có] + mở rộng | `quality_report` | Lỗi cứng → `failed`; nghi vấn → `needs_review` |
| dedup | `dedup.py` | exact: dừng với `duplicate` [Có]; near: đánh dấu | Near-duplicate → `review_items(kind=data_conflict)` |
| mask PII | `pii.py` | text đã thay token | Không bao giờ để PII qua bước này |
| units | `units.py` | giá trị quy đổi + `raw_value` | Đơn vị không nhận ra → `needs_review` |
| chunk / extract | `chunkers/` + `tables/` | `chunks`, dòng bảng có cấu trúc | — |
| store | `PostgresDocumentStore.write` [Có] | 1 transaction cho document + chunks + rows + assets | Rollback toàn bộ tài liệu |

**Kiểm tra validate cho bảng:**

- Header nhận diện được và khớp danh sách cột mong đợi của loại bảng.
- Mọi ô số parse được theo locale Việt Nam (`1.500.000` = một triệu rưỡi; `1,5` = một phẩy năm). Ô mơ hồ (`1.500` không rõ đơn vị nghìn) → `needs_review`.
- Đơn vị có mặt hoặc suy ra được từ header.
- Bảng có dòng tổng → kiểm tra tổng; lệch → `needs_review`. Ghi nhớ: tổng khớp không chứng minh nguồn đúng.
- Giá trị nằm ngoài khoảng hợp lý khai báo cho `attribute` trong `structured.py` → `needs_review`, không tự sửa. Khoảng được đặt khi thêm thuộc tính, dựa trên dữ liệu thật đã thu.

**Mask PII:**

| Loại | Nhận diện | Token |
|---|---|---|
| VIN | 17 ký tự `[A-HJ-NPR-Z0-9]` | `<VIN_n>` |
| Biển số | mẫu biển số VN (`30A-123.45`, `51K12345`, …) | `<PLATE_n>` |
| Số điện thoại | `(\+84|0)[35789]\d{8}` có/không dấu cách, chấm | `<PHONE_n>` |
| Email | regex email | `<EMAIL_n>` |
| CCCD | 12 chữ số đứng riêng | `<ID_n>` |

Đếm số lượng mask vào `quality_report`; không lưu giá trị gốc ở đâu trong luồng ingestion.

**Chunking:** giữ `fixed` [Có] làm baseline; tuần 2 thêm `heading` (chia theo cấu trúc mục, gộp đoạn ngắn, cắt đoạn dài theo câu) và `table` (§3.2). Tuần 2 so sánh `fixed` vs `heading` trên cùng nguồn và câu hỏi; chunker thắng thành mặc định trong `configs/base.yaml`.

---

## 6. Snapshot và phát hành

```sql
create table snapshots (
  snapshot_id        text primary key,     -- snap-YYYYMMDD-<8 hex> tất định [Có]
  chunk_config_hash  char(8) not null,
  embedding_model    text not null,
  status             text not null default 'candidate'
      check (status in ('candidate', 'active', 'retired', 'rejected')),
  parent_snapshot_id text references snapshots(snapshot_id),
  eval_summary       jsonb,                 -- kết quả regression gate
  created_at         timestamptz not null default now(),
  activated_at       timestamptz,
  activated_by       text
);
create unique index one_active_snapshot on snapshots ((status)) where status = 'active';

create table snapshot_documents (
  snapshot_id text not null references snapshots(snapshot_id),
  doc_id      text not null references documents(doc_id),
  primary key (snapshot_id, doc_id)
);
```

**Quy tắc chọn dữ liệu cho một truy vấn** (dùng chung cho retrieval và mọi tool, cài một lần trong `storage/repositories/current.py`):

```sql
-- tài liệu hiện hành tại ngày :as_of trong snapshot active
with docs as (
  select d.*
  from documents d
  join snapshot_documents sd using (doc_id)
  join snapshots s using (snapshot_id)
  where s.status = 'active' and d.quality_status = 'passed'
),
ranked as (
  select *, row_number() over (
    partition by coalesce(doc_family, doc_id)
    order by coalesce(effective_date, retrieved_at::date) desc
  ) as rn
  from docs
  where coalesce(effective_date, retrieved_at::date) <= :as_of
)
select * from ranked where rn = 1;
```

- `as_of` mặc định là ngày hiện tại. `check_warranty` truyền **ngày mua** để áp dụng đúng chính sách lúc mua.
- `effective_until` của một bản = `effective_date` của bản kế tiếp cùng family trong cùng snapshot; tính lúc hiển thị.
- BM25 build từ chunk của snapshot active, sau đó lọc theo tập `doc_id` hiện hành của `as_of`. Dense query thêm điều kiện `doc_id = any(:current_doc_ids)`.
- `content_origin = 'approved_generated'` mặc định **không** nằm trong tập bằng chứng của `search_docs` ([REVIEW §5.4](REVIEW-AND-UPDATES.md#54-xuất-bản)).

**Tại sao rollback nhất quán:** chunk, embedding và dòng bảng đều gắn `doc_id`; snapshot chỉ là danh sách `doc_id`. Đổi snapshot active là đổi đồng thời mọi thứ, không có trạng thái nửa chừng.

---

## 7. Bảng vận hành

### 7.1 `review_items` và `review_revisions`

```sql
create table review_items (
  review_id     text primary key,
  kind          text not null check (kind in (
                  'warranty_request', 'test_drive_request', 'source_update',
                  'data_conflict', 'generated_content', 'asset_caption')),
  state         text not null check (state in (
                  'draft', 'in_review', 'approved', 'rejected', 'published', 'cancelled')),
  title         text not null,
  current_rev   int not null default 1,
  contact       jsonb,          -- chỉ với *_request: tên/SĐT thật; không bao giờ đưa vào prompt/trace
  created_by    text not null,  -- 'user:<session>' | 'worker' | 'admin:<tên>'
  trace_id      uuid,
  snapshot_id   text references snapshots(snapshot_id),
  created_at    timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  version       int not null default 1   -- optimistic lock
);

create table review_revisions (
  review_id  text not null references review_items(review_id),
  rev        int not null,
  payload    jsonb not null,    -- nội dung theo kind (xem REVIEW-AND-UPDATES §2.2)
  evidence   jsonb not null default '[]',   -- citation
  edited_by  text not null,
  edited_at  timestamptz not null default now(),
  primary key (review_id, rev)
);
```

Mỗi lần sửa tạo `rev` mới, không ghi đè. `approved` luôn gắn với một `rev` cụ thể (ghi trong `audit_log`); sửa sau khi duyệt tạo `rev` mới và đưa item về `in_review`.

### 7.2 `audit_log`

```sql
create table audit_log (
  id          bigserial primary key,
  at          timestamptz not null default now(),
  actor       text not null,       -- 'admin:<tên>' (từ API key) | 'worker'
  action      text not null,       -- 'submit', 'approve', 'reject', 'edit', 'publish',
                                   -- 'activate_snapshot', 'rollback', 'cancel'
  target_type text not null,       -- 'review_item' | 'snapshot'
  target_id   text not null,
  from_state  text, to_state text,
  rev         int,
  diff        jsonb,               -- tóm tắt thay đổi
  reason      text not null default ''
);
```

Chỉ `insert`. Không có route hay code nào `update` / `delete` bảng này. Reject và rollback bắt buộc có `reason`.

### 7.3 `traces`

```sql
create table traces (
  trace_id       uuid primary key,
  at             timestamptz not null default now(),
  origin         text not null check (origin in ('chat', 'eval_baseline', 'content')),
  question_masked text not null,
  steps          jsonb not null,   -- xem AGENT-TOOLS §5
  behavior       text not null,
  stop_reason    text not null,    -- 'final', 'max_steps', 'timeout', 'budget', 'loop', 'error'
  snapshot_id    text,
  prompt_version text, llm_model text,
  input_tokens   int, output_tokens int,
  cost_usd       numeric(10,5),
  latency_ms     int,
  eval_run_id    text              -- có giá trị khi trace sinh ra từ eval
);
create index on traces (at);
```

### 7.4 `source_checks` và `alerts`

```sql
create table source_checks (
  source_uri     text primary key,
  doc_family     text not null,
  check_every    interval not null,    -- giá: 1 ngày; chính sách: 7 ngày; manual: 30 ngày
  last_checked_at timestamptz,
  last_changed_at timestamptz,
  etag           text, last_modified text,
  last_checksum  char(64),
  last_status    text                  -- 'unchanged', 'changed', 'failed', 'blocked'
);

create table alerts (
  id         bigserial primary key,
  rule       text not null,
  dedup_key  text not null,
  severity   text not null check (severity in ('info', 'warn', 'critical')),
  message    text not null,
  first_at   timestamptz not null default now(),
  last_at    timestamptz not null default now(),
  count      int not null default 1,
  resolved_at timestamptz
);
create unique index open_alert on alerts (dedup_key) where resolved_at is null;
```

---

## 8. Thứ tự migration

| Tuần | Migration | Nội dung |
|---|---|---|
| 1 [Có] | `0001`, `ingestion_v2_sections`, `0002` | `documents`, `chunks` (+ `section_id`), `chunk_embeddings` |
| 2 | `0003_document_versions` | Cột §3.1, §3.2; backfill `doc_family = doc_id`, `quality_status = 'passed'` cho dữ liệu cũ |
| 2 | `0004_assets` | `assets` |
| 2 | `0005_structured_tables` | §4: `vehicle_versions`, `prices`, `specs`, `fixed_fees`, `locations` (đã có nguồn) |
| Khi có nguồn | `00xx_fee_rules`, `00xx_warranty`, `00xx_maintenance` | §4.5–4.7, chỉ tạo khi đã thu thập văn bản chính thức |
| 2 | `0006_snapshots` | `snapshots`, `snapshot_documents`; tạo snapshot active từ dữ liệu hiện có |
| 4 | `0007_review_audit` | `review_items`, `review_revisions`, `audit_log` |
| 4 | `0008_traces` | `traces` |
| 5 | `0009_source_checks_alerts` | `source_checks`, `alerts` |

Migration đã merge là bất biến; sửa bằng migration mới. Mỗi migration có `downgrade` chạy được trên Postgres local.

---

## 9. Lưu trữ file

| Đường dẫn | Nội dung | Commit? |
|---|---|---|
| `data/manifest/sources.yaml` | Danh sách nguồn | Có |
| `data/reference/` | Dữ liệu team soạn: `component_aliases.csv`, khóa `attribute` mẫu | Có |
| `data/synthetic/` | 20–30 tài liệu nhỏ có lỗi cài sẵn + file nhãn lỗi | Có (không có PII thật) |
| `data/raw/` | Tài liệu gốc, ảnh, output scraper | Không |
| `data/processed/` | Export snapshot JSONL | Không |
| `evals/` | Dataset, run file, kết quả | Có |
