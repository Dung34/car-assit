# data — Car Assistant



Pipeline ingestion đã có trong ``; xem
[hướng dẫn chạy](../docs/INGESTION.md).

Thu thập nguồn ngoài và quản lý catalog thuộc `scripts/scape/`.
Adapter `scripts/scape/inputs.py` đọc/validate catalog, chọn các nguồn đủ metadata
và resolve đường dẫn file local cho ingestion. Ingestion chỉ đọc nội dung file
đã có để tạo chunk; không chạy discovery, tải mạng hoặc cập nhật catalog.
Nếu thiếu file, chạy collector của nhóm trước; `ingest --fetch` đã bỏ.

Brochure dùng manifest riêng `manifest/brochures.yaml` và CLI
`scripts.scrape brochures`. Hướng dẫn sử dụng dùng `manifest/manuals.yaml` và CLI
`scripts.scrape manuals`. Sổ bảo hành dùng catalog gộp `manifest/warranty_books.yaml`
và CLI `scripts.scrape warranty`. Chính sách bán hàng dùng catalog gộp
`manifest/sales_policies.yaml` và CLI `scripts.scrape sales`. Dữ liệu raw được đặt theo nhóm.

- `manifest/catalog.yaml`: danh mục khảo sát nguồn (URL đầu mối, nhóm nội dung, lịch kiểm tra, trạng thái).
- `manifest/brochures.yaml`: 9 brochure PDF theo model `Document`; collector chỉ cập nhật manifest này.
- `manifest/sources.yaml`: nguồn đã xác minh ngoài các catalog nhóm; hiện giữ ERG VF 3.
- `manifest/sales_policies.yaml`: nguồn PDF, discovery theo nhóm/năm và thời hạn đã duyệt.
- `raw/sale-policies/<doc_id>.pdf`: chính sách bán hàng; chỉ PDF, không chia thư mục con theo năm.
- `manifest/sales_policy_validity_review.yaml`: bằng chứng và quyết định duyệt thời hạn, dùng riêng khi cần.
- `raw/brochures/<doc_id>.pdf`: brochure ô tô gốc, không commit.
- `raw/brochures/<doc_id>.meta.json`: URL nguồn, URL cuối (nếu đã quan sát), checksum, kích thước và ngày tải.
- `processed/brochures/<run_id>/report.json`: kết quả `downloaded`, `present`, `error` theo từng lượt chạy.
- `manifest/warranty_books.yaml`: catalog duy nhất chứa metadata PDF và discovery cho ba trang đầu mối.
- `raw/warranty/<doc_id>.pdf`: sổ bảo hành PDF nguyên bản; thư mục này chỉ chứa PDF.
- `processed/warranty/<run_id>/report.json`: kết quả discovery/tải; HTML đối chiếu được lưu cùng lượt discovery.
- `raw/samples/`: tài liệu mẫu Theon.
- `manifest/manual_survey.yaml`: khảo sát xe/năm, PDF/HTML và kết quả thu thập gần nhất.
- `manifest/manuals.yaml`: tài liệu hướng dẫn đã đăng ký ingestion, theo schema `Document`.
- `raw/manuals/pdf/<doc_id>.pdf`: PDF hướng dẫn gốc; sidecar `<doc_id>.meta.json` giữ provenance.
- `raw/manuals/html/<doc_id>.md`: một Markdown đủ mục lục cho từng xe/năm; thư mục này chỉ chứa `.md`.
- `processed/manuals/cache/<doc_id>/`: menu và JSON từng chương để chạy tiếp/đối chiếu.
- `processed/manuals/<run_id>/report.json`: báo cáo từng lượt khảo sát/thu thập.
- `processed/chunks.jsonl`: chunk đúng contract, không commit.
- `processed/snapshot.json`: checksum nguồn, cấu hình và ID snapshot, không commit.

Chỉ commit manifest và dữ liệu test nhỏ không nhạy cảm. Fixture contract là dữ liệu
giả lập, không dùng làm kết quả thực nghiệm thật. Quy trình: thêm trang đầu mối vào
`catalog.yaml` → kiểm tra domain, liên kết, tệp và quyền sử dụng → mỗi tài liệu cụ thể
đã tải đưa vào manifest của nhóm (`brochures.yaml` cho brochure, `manuals.yaml`
cho hướng dẫn, `warranty_books.yaml` cho bảo hành, `sales_policies.yaml` cho bán hàng) → ingest. Không sửa artifact của team khác nếu chưa thống
nhất; sản phẩm phát triển liên tục qua 5 tuần.

## Thu thập brochure PDF

Chạy từ thư mục gốc repo, dùng Python của `.venv`:

```bash
python -m scripts.scrape brochures --dry-run
python -m scripts.scrape brochures
python -m scripts.scrape brochures --doc-id vf6-brochure-vi-2026
```

`brochures.yaml` dùng khóa `sources:` như manifest ingestion, nhưng chỉ chấp nhận
`format: pdf` và `doc_type: spec_sheet` với URL VinFast đã xác minh. Khai báo URL
và metadata trước; `checksum_sha256` và `retrieved_at` có thể là `null` cho tài liệu
mới. Collector kiểm tra metadata, tải PDF, ghi raw/sidecar theo nhóm và cập nhật
checksum/ngày tải vào chính manifest này. Thêm URL trong `catalog.yaml` chưa tự
đăng ký vào collector.

`DATA_DIR` được đọc qua settings như scraper của nhánh gốc. `--data-dir PATH`
ghi đè thư mục dữ liệu; mặc định manifest nằm trong `DATA_DIR/manifest/`.
`--manifest PATH` chọn manifest brochure khác. `--out PATH` chỉ đổi thư mục báo cáo,
raw vẫn ở `DATA_DIR/raw/brochures/`. Đường dẫn tương đối tính từ thư mục gốc repo.
`--dry-run` chỉ kiểm tra cấu hình và liệt kê, không tải hoặc ghi file.

File đã có và khớp checksum được giữ nguyên cùng ngày tải. File local sai checksum
hoặc remote thay đổi nội dung sẽ báo lỗi; giữ bản cũ và đăng ký `doc_id` mới khi
đã xác minh phiên bản. Lỗi một brochure được ghi vào report rồi xử lý tiếp các mục
khác; CLI trả exit code 1 nếu có lỗi. Mỗi lượt chạy lưu report riêng.

Sau khi tài liệu đã được kiểm tra và chuẩn bị DB/migration theo hướng dẫn ingestion:

```bash
python -m scripts.ingest --manifest data/manifest/brochures.yaml
```

Ingestion đọc trực tiếp PDF từ `raw/brochures/`. Brochure không được sao chép sang
`sources.yaml`; muốn ingest các nhóm còn lại, chạy riêng manifest đó. Snapshot/chunks
hiện vẫn xuất toàn bộ corpus DB vào `processed/`; báo cáo thu thập brochure nằm ở
`processed/brochures/`. PDF hợp lệ chưa đảm bảo có lớp text; VF 3 đã được catalog
ghi nhận cần OCR. Luồng này không tự OCR hoặc chuyển PDF thành Markdown.

## Thu thập hướng dẫn sử dụng (manuals)

Chạy từ thư mục gốc repo, sau khi kích hoạt `.venv`:

```bash
# Gọi API chính thức, khảo sát mọi mẫu xe/năm và cập nhật manual_survey.yaml
python -m scripts.scrape manuals discover

# Chỉ kiểm tra manifest và liệt kê; không gọi mạng hoặc ghi file
python -m scripts.scrape manuals collect --dry-run

# Tải các PDF đã khảo sát và ghép HTML của năm mới nhất từng mẫu xe
python -m scripts.scrape manuals collect

# Lọc mẫu xe hoặc loại nguồn
python -m scripts.scrape manuals collect --model 'Herio Green'
python -m scripts.scrape manuals collect --kind pdf
python -m scripts.scrape manuals collect --kind html --model 'EB 8' --refresh
```

`discover` gọi `carModel` và menu API bằng `model_name`, phân loại `pdf`,
`html_only`, `no_content`, `error`. Survey chứa tất cả năm; HTML được chọn ở năm
lớn nhất của mỗi mẫu xe nếu năm đó là `html_only`. Mọi mục PDF được giữ theo năm.
Năm trên cổng OM là lựa chọn năm xe, không tự dùng làm ngày hiệu lực tài liệu.

`collect` dùng `DATA_DIR` qua settings. `--data-dir PATH` đổi thư mục dữ liệu;
`--out PATH` chỉ đổi thư mục báo cáo. Đường dẫn tương đối tính từ thư mục gốc repo.
`--workers` (1-6, mặc định 3) và `--delay` (tối thiểu 0.1 giây, mặc định 0.2)
điều khiển các request HTML. `--refresh` buộc tải lại chương HTML, vẫn kiểm tra
checksum phiên bản đã đăng ký.

PDF được kiểm tra domain OM, content type, chữ ký PDF, kích thước tối đa 200 MB
và checksum. File đã có và khớp checksum được bỏ qua, giữ ngày tải đã ghi nhận.
HTML gọi từng chương, dùng lại cache khi revision khớp, giữ thứ tự mục lục và URL
nguồn trong Markdown. Chỉ xuất `.md` khi mọi mục đã được xử lý; mục rỗng do chính
API được ghi rõ. Mục chỉ có liên kết ngoài và mục có hình ảnh được liệt kê trong
report; ảnh vẫn là URL, chưa tải hoặc OCR.

Mỗi tài liệu thành công được đăng ký tự động vào `manuals.yaml`. Lỗi/thiếu chương
được ghi báo cáo rồi tiếp tục các xe khác; không xuất Markdown dở dang hoặc sửa
manifest ingestion của bản hoàn chỉnh trước đó. Nếu nội dung thay đổi checksum,
collector giữ artifact đã đăng ký và báo cần tạo phiên bản/doc_id mới. Các trường
metadata ngữ nghĩa đã có (tên, model, năm, điều kiện sử dụng) được giữ nguyên.

Ingest riêng nhóm hướng dẫn sau khi chuẩn bị DB và migration:

```bash
python -m scripts.ingest --manifest data/manifest/manuals.yaml
```

`manuals.yaml` hiện giữ nguyên 25 tài liệu cũ (5 PDF và 20 Markdown). PDF dùng trích
dẫn theo trang; Markdown dùng heading. Ingestion không tự OCR hoặc tải nội dung
của tài liệu liên kết ngoài. `complete` chỉ xác nhận đã xử lý đủ mục lục, chưa thay
thế kiểm tra bảng, cảnh báo hoặc nội dung phụ thuộc vào hình ảnh.

Các lệnh cũ vẫn được chuyển tiếp tới pipeline mới:

```bash
python -m scripts.collect_manual_pdfs discover
python -m scripts.collect_manual_pdfs download
python -m scripts.collect_manual_html --model 'EB 8'
```

`manual_pdfs.yaml` và `manual_html.yaml` đã được gộp vào `manual_survey.yaml`:
giữ đủ 50 cặp xe/năm và tiến độ 20 hướng dẫn HTML trong trường `collection`.
Dữ liệu cache cũ trong `raw/manuals-html/` được chuyển về `processed/manuals/cache/`
khi thu thập mẫu xe tương ứng. PDF cũ trong `raw/manuals/` và Markdown cũ trong
`derived/manuals/` chỉ được chuyển sang cấu trúc mới khi checksum khớp manifest.
Collector không tạo thêm `derived/manuals/`.

## Thu thập sổ bảo hành PDF (warranty)

Chạy từ thư mục gốc repo, trong môi trường `.venv`:

```bash
# Đọc ba trang đầu mối, lấy các liên kết Sổ bảo hành PDF
python -m scripts.scrape warranty discover

# Chỉ kiểm tra catalog và liệt kê đường dẫn, không gọi mạng hoặc ghi file
python -m scripts.scrape warranty collect --dry-run

# Tải các PDF còn thiếu, bỏ qua các bản đã tải và khớp checksum
python -m scripts.scrape warranty collect

# Chọn nhóm phương tiện, mẫu xe hoặc tài liệu cụ thể
python -m scripts.scrape warranty collect --vehicle-group buses
python -m scripts.scrape warranty collect --model 'VF 3'
python -m scripts.scrape warranty collect --doc-id vinfast-vf3-warranty-policy-vi-v1-5
```

`warranty_books.yaml` gộp hai phần: `sources` là metadata `Document` (cho phép
checksum/ngày tải null trước khi thu thập); `discovery.pages` là ba trang nguồn và
`discovery.documents` giữ nhóm xe, nhãn áp dụng, trạng thái, URL cuối và kích thước.
Danh sách ban đầu gồm 23 PDF (17 ô tô, 3 xe máy điện, 3 EBus). Các checksum PDF ô tô
đã biết được giữ; ngày trích Markdown cũ không được dùng làm ngày tải PDF.

`discover` chỉ lấy liên kết PDF có nhãn Sổ bảo hành, tránh lẫn hướng dẫn sử dụng.
Nó chuẩn hóa URL tương đối/Unicode, giữ query, loại trùng và cập nhật theo từng trang
thành công. Trang lỗi hoặc không tìm được liên kết không làm xóa danh sách cũ.
Liên kết vắng trên một trang đọc thành công được đánh dấu `listed: false`; file và
metadata đã có vẫn được giữ. Nhãn điều kiện pin/thời điểm xuất hóa đơn của xe máy
được giữ nguyên trong `applicability_text`, không tự điền `effective_date`.

Nếu HTTP bị chặn, lưu trang trong trình duyệt thành HTML rồi chạy discovery cho
đúng nhóm, vẫn tự trích URL từ HTML đó:

```bash
python -m scripts.scrape warranty discover --vehicle-group motorcycles --html-file /tmp/warranty-motorcycles.html
```

`collect` chỉ tạo PDF trong `raw/warranty/`, không tạo Markdown, sidecar JSON hoặc
`derived/`. Metadata được ghi nguyên tử vào chính catalog sau mỗi file; lỗi từng
file được ghi lại và xử lý tiếp. CLI trả exit code 1 nếu có lỗi. PDF được kiểm tra
URL, redirect, content type, chữ ký PDF, kích thước tối đa 100 MB và checksum.
`--refresh` kiểm tra lại nguồn, vẫn giữ bản cũ khi nội dung thay đổi. File local sai
checksum cũng không bị ghi đè. PDF đã có checksum nhưng chưa có ngày tải sẽ được
tải lại để có provenance thật; không dùng mtime làm ngày tải.

`DATA_DIR` qua settings; `--data-dir PATH` ghi đè thư mục dữ liệu. `--manifest PATH`
chọn catalog khác. `--out PATH` chỉ đổi nơi chứa report/HTML đối chiếu. Đường dẫn
tương đối tính từ thư mục gốc repo.

Khi cần ingest toàn bộ nội dung sổ PDF, chuẩn bị DB/migration rồi chạy:

```bash
python -m scripts.ingest --manifest data/manifest/warranty_books.yaml
```

Loader kiểm tra schema catalog và chỉ lấy các mục đã có checksum cùng ngày tải.
Các mục còn chờ/lỗi tải lần đầu được bỏ qua; khi chưa có mục hoàn tất CLI báo lỗi.
Ingest không tự OCR và không giới hạn ở dải trang chính sách. ID sổ PDF mới khác
ID Markdown trích đoạn cũ, tránh xung đột checksum trong DB. Dữ liệu đã có trong DB
không tự bị xóa; cần chủ động chọn corpus nếu trước đây đã ingest cả hai loại.

Lệnh `python -m scripts.extract_warranty_policies --fetch` được giữ làm alias cho
collector PDF mới. PDF cũ trong `raw/warranty-books/` được chuyển sang tên/đường dẫn
mới khi checksum khớp. Các bản Markdown cũ trên máy không bị xóa và không thuộc đầu
ra hiện tại.


## Thu thập chính sách bán hàng (sales)

Chạy từ thư mục gốc repo, sau khi kích hoạt `.venv`:

```bash
# Đọc trang đầu mối, tìm PDF thuộc mục năm 2026 cho ô tô và xe máy điện
python -m scripts.scrape sales discover

# Kiểm tra danh sách và đường dẫn; không tải, không ghi file
python -m scripts.scrape sales collect --dry-run

# Tải các PDF đã phát hiện, cập nhật checksum/ngày tải vào catalog
python -m scripts.scrape sales collect

# Chọn riêng một nhóm hoặc tải thử một tài liệu
python -m scripts.scrape sales discover --vehicle-group motorcycles
python -m scripts.scrape sales collect --vehicle-group cars --limit 1
```

Trang đầu mối là <https://vinfastauto.com/vn_vi/hop-dong-va-chinh-sach/chinh-sach>.
Discovery theo các trang chính sách trong phạm vi được chọn, dùng tiêu đề nhóm và
mục năm để phân loại; không suy năm lưu trữ từ tên PDF hoặc đoán URL `/2026` cho
xe máy điện. Các mục hợp đồng mẫu, trái phiếu, khuyến mãi và báo cáo tài chính
không thuộc luồng này. Năm lưu trữ không phải ngày hiệu lực của chính sách.
Mặc định catalog chọn `archive_years: [2026]` và hai nhóm `cars`, `motorcycles`.
`--year 2026` ghi đè phạm vi cho lượt chạy; có thể lặp tùy chọn này cho nhiều năm.
`--vehicle-group` chọn một nhóm, không truyền sẽ dùng các nhóm trong catalog.

Nếu HTTP bị từ chối, có thể đọc trang bằng Chrome đã cài với Playwright, hoặc dùng
HTML đã lưu từ trình duyệt. Không lưu bản HTML mới trong thư mục output:

```bash
python -m scripts.scrape sales discover --browser
python -m scripts.scrape sales discover --browser --headed
python -m scripts.scrape sales discover --vehicle-group cars --year 2026 --html-file /duong/dan/trang-2026.html
```

HTML đã lưu chỉ được đọc một lần, không theo liên kết ra mạng. Nên giữ đầy đủ
heading nhóm/năm; nếu trang chỉ có danh sách PDF, chỉ định đúng một nhóm và một
năm như ví dụ để cung cấp ngữ cảnh. Chỉ dùng HTML của mục chính sách tương ứng.

Catalog `sales_policies.yaml` gồm:

- `sources`: metadata tài liệu theo `Document`; mục mới có checksum/ngày tải `null`.
- `discovery`: URL gốc, phạm vi mặc định, các lần xuất hiện theo nhóm/năm/trang nguồn,
  trạng thái tải, lỗi và tổng kết lượt chạy gần nhất.
- `validity`: thời hạn đã duyệt, gắn với checksum của PDF, không tự thay đổi khi discovery.

Đầu ra thu thập chỉ là `raw/sale-policies/<doc_id>.pdf`; không xuất Markdown,
sidecar hoặc báo cáo trong `processed/`. Kết quả in ra terminal và lưu trạng thái
trong catalog. PDF dùng chung URL qua nhiều mục chỉ có một nguồn và nhiều
`occurrences`. Liên kết không còn được thấy sẽ được đánh dấu `listed: false`
trong phạm vi khảo sát thành công; giữ bản ghi và PDF cũ. Thiếu nội dung hoặc
lỗi một phạm vi sẽ báo exit code 1, không coi phạm vi đó đã khảo sát đầy đủ.

`collect` chỉ chọn occurrence đang được liệt kê, khớp nhóm/năm. `--doc-id` chọn
ID cụ thể, `--refresh` yêu cầu tải kiểm tra lại. File local sai checksum hoặc
remote đổi nội dung sẽ báo lỗi và giữ bản đã đăng ký; cần xác minh rồi tạo phiên
bản/doc_id mới. Lỗi một PDF không ngăn xử lý các mục còn lại. File hợp lệ được
bỏ qua khi chạy lại và giữ ngày tải. PDF ở cấu trúc cũ
`raw/sales-policies/<year>/` được chuyển sang thư mục mới khi checksum khớp.
`--data-dir`/`--manifest` ghi đè cấu hình; đường dẫn tương đối tính từ app.

Sau khi chuẩn bị DB/migration, có thể ingest riêng các PDF đã sẵn sàng:

```bash
python -m scripts.ingest --manifest data/manifest/sales_policies.yaml
```

`download_sources` không xử lý catalog gộp này. Lệnh cũ
`python -m scripts.collect_sales_policies download` chuyển tiếp sang collector mới.
30 nguồn ô tô cũ và các thời hạn đã duyệt được giữ nguyên; lần discovery tiếp theo
mới bổ sung nguồn xe máy điện. Không chạy trích xuất thời hạn trong `discover` hay
`collect`. Khi cần xử lý riêng, dùng `scripts.extract_sales_policy_validity`
(`extract` → duyệt → `apply`); bước áp dụng kiểm tra checksum của cả
catalog, bản review và PDF local trước khi cập nhật `validity`.


## Thu thập toàn bộ trang xe từ vinfastvn.vn

Chạy từ root repo trong terminal VS Code (Linux/macOS):

```bash
cd car-assistant
source .venv/bin/activate

# Chỉ xem và lưu danh sách URL, chưa tải trang xe
python -m scripts.scrape vinfastvn --list-urls

# Tự lấy danh sách URL rồi crawl toàn bộ trang xe API trả về
python -m scripts.scrape vinfastvn

# Hoặc chỉ crawl một trang cụ thể
python -m scripts.scrape vinfastvn https://vinfastvn.vn/vinfast-vf-2/
```

Nếu chưa activate, gọi `.venv/bin/python` thay cho `python` từ thư mục gốc repo.
Cách chuẩn bị môi trường và activate trên Windows nằm trong
[README của app](../README.md#setup).

Scraper đọc WooCommerce Store API, lấy trường `permalink`, đọc đủ các trang và loại
URL trùng. Mỗi trang xe được lưu thành:

```text
raw/vinfastvn/vinfastvn-<slug>.html
raw/vinfastvn/vinfastvn-<slug>.md
processed/vinfast_cars/<slug>/sections.json
processed/vinfast_cars/<slug>/sections.md
```

Ví dụ `<slug>` là `vinfast-vf-2`. `--out PATH` chỉ đổi thư mục processed; raw vẫn nằm
trong `DATA_DIR/raw/vinfastvn/`. Nội dung gồm giá và điều kiện, khuyến mại, đoạn văn,
bảng thông số/nội thất/an toàn và link ảnh thông số. Các trang Green có bố cục một mục
Tổng Quan vẫn giữ được heading con, dòng ngắn và bảng; phần tính phí/trả góp được bỏ.
Thông số trong ảnh chưa OCR, ảnh chưa được tải thành file riêng. Scraper đánh dấu
`official_vinfast_domain: false`; cần đối chiếu giá/thông số với nguồn chính thức.

Kết quả ngày 06/11/2026: **15/15 URL**, có 15 HTML và 15 Markdown. Xem
[danh sách URL](processed/vinfast_cars/car_urls.json),
[thư mục raw](raw/vinfastvn) và
[báo cáo kiểm tra](processed/vinfast_cars/crawl-report.json).
Báo cáo này được tổng hợp sau lần chạy, CLI chưa tự tạo/cập nhật `crawl-report.json`.
Các artifact bị gitignore nên chỉ có trên máy đã crawl. Lỗi request/parsing làm CLI
dừng; file đã hoàn thành vẫn được giữ. Chạy lại sẽ tải và ghi lại các trang được chọn.
Thu thập trang xe chưa tự thêm vào manifest hay ingest vào DB.


## Ingest địa điểm locator

Nạp locator bằng CLI riêng (từ thư mục gốc repo), không dùng manifest PDF/Markdown:

```bash
python -m scripts.ingest_locations --input data/raw/vinfast_locators/vinfast-locators-2540.json --dry-run
python -m scripts.ingest_locations --input data/raw/vinfast_locators/vinfast-locators-2540.json
```

Thay tên file theo generation thực tế. Cần chạy migration và cấu hình `DATABASE_URL`
trước khi nạp thật; xem [hướng dẫn locator](../docs/LOCATIONS.md).



## Hợp nhất nguồn VF 3 từ nhánh data-scrapers

Giữ nguyên metadata và ID `vinfast-vf3-emergency-response-vi-v4` trong `sources.yaml`.
Sổ bảo hành cùng PDF/checksum dùng ID cũ `vinfast-vf3-warranty-policy-vi-v1-5`
trong `warranty_books.yaml`, thay cho ID `vf3-warranty-book-vi` của static. Như vậy
nguồn đã ingest trước đây giữ định danh. Không xóa hoặc sửa DB khi merge code.

File raw bị gitignore nên máy khác cần chạy collector/downloader hoặc chuyển bản
local đã kiểm checksum vào đường dẫn mới. Giữ bản cũ đến khi xác minh xong:

- ERG: `raw/manuals/pdf/vinfast-vf3-emergency-response-vi-v4.pdf`.
- Sổ bảo hành: `raw/warranty/vinfast-vf3-warranty-policy-vi-v1-5.pdf`.

```bash
python -m scripts.download_sources --manifest data/manifest/sources.yaml
python -m scripts.scrape warranty collect --doc-id vinfast-vf3-warranty-policy-vi-v1-5
python -m scripts.ingest --manifest data/manifest/sources.yaml
python -m scripts.ingest --manifest data/manifest/warranty_books.yaml
```

Chỉ ingest các catalog đã có đủ file local. Merge không tự thu thập toàn bộ PDF
hoặc thực hiện migration DB; metadata đủ SHA/ngày tải không thay cho file thực tế.
