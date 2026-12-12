import io
import json
from types import SimpleNamespace
from urllib.robotparser import RobotFileParser

import pytest

from scripts.scape import vinfastvn
from scripts.scape.locators import classify, load_rows, parse_point
from scripts.scape.vinfastvn import (
    PRODUCTS_API,
    SITE,
    CarPage,
    discover_urls,
    page_slug,
    parse_page,
    to_markdown,
)

HANOI, HCMC = "2483", "5072"
BODY = "VF 9 là mẫu SUV điện cỡ lớn với không gian rộng rãi cho cả gia đình khi đi đường dài."
PAGE = f"""
<title>VF 9</title>
<table><tr><td>VF 9 Eco</td><td><span>1.348.000.000 VND</span></td><td>1.226.680.000 VND</td></tr>
</table>
<h2>Tổng Quan VinFast VF 9</h2>
<p>Liên hệ ngay Hotline để nhận ưu đãi tốt nhất trong tháng này cho khách hàng mua xe.</p>
<p>{BODY}</p>
<p>Hình ảnh xe VINFAST VF9 tại VinFast Việt Nam cho khách hàng tham khảo trước khi mua.</p>
<h2>Ngoại Thất VinFast VF 9</h2>
<img src="/wp-content/uploads/a.png"><img src="/wp-content/uploads/a.png">
<h2>Hình ảnh VinFast VF 9</h2>
<p>{BODY} Đoạn này nằm ngoài các mục cần lấy.</p>
"""


@pytest.mark.parametrize(
    ("province_id", "address", "label", "expected"),
    [
        (HANOI, "Cầu Giấy, Hà Nội", HANOI, (HANOI, "id+geo", False)),
        (HANOI, "Số 455 Hoàng Quốc Việt", HCMC, (HCMC, "geo_over_id", True)),
        (None, "Biên Hoà, Đồng Nai", HCMC, (None, None, False)),
        (HANOI, "Mỹ Đức", None, (HANOI, "id_only", True)),
        (None, "123 Xa lộ Hà Nội", HCMC, (HCMC, "geo_only", False)),
    ],
)
def test_classify_reconciles_id_geo_and_address(province_id, address, label, expected) -> None:
    assert classify(province_id, address, True, label, 1.0) == expected


def test_classify_flags_rows_without_coordinates() -> None:
    assert classify(HCMC, "Thủ Đức", False, None, 0) == (HCMC, "no_valid_coords", True)


def test_parse_point_fixes_swapped_coordinates() -> None:
    assert parse_point({"lat": "106.6", "lng": "10.7"}) == (10.7, 106.6)
    assert parse_point({"lat": "1.0", "lng": "1.0"}) is None


def test_load_rows_rejects_empty_source() -> None:
    with pytest.raises(ValueError):
        load_rows(b'{"data": []}')


def test_parse_page_keeps_content_and_drops_sales_text() -> None:
    page = parse_page("https://vinfastvn.vn/vinfast-vf-9/", PAGE.encode())

    assert page["sections"]["tong_quan"]["paragraphs"] == [BODY]
    assert page["sections"]["ngoai_that"]["images"] == [
        "https://vinfastvn.vn/wp-content/uploads/a.png"
    ]
    assert page["prices"] == [
        {
            "version": "VF 9 Eco",
            "list_price": "1.348.000.000 VND",
            "promo_price": "1.226.680.000 VND",
        }
    ]


def test_car_page_ignores_navigation_text() -> None:
    parser = CarPage()
    parser.feed(f"<h2>An Toàn VF 9</h2><nav><p>{BODY}</p></nav>")

    assert parser.sections["an_toan"]["paragraphs"] == []


def test_promotions_keep_short_terms_visible_text_and_dates() -> None:
    raw = """
    <div class="product-khuyen-mai-container">
      <h3>CHƯƠNG TRÌNH KHUYẾN MÃI</h3>
      <p>Ưu đãi VF 2:</p>
      <div><ul>
        <li>Đặt cọc 50 triệu</li>
        <li><span data-mention="Giảm 5%">Giảm 6</span><strong>% cho Công an</strong></li>
        <li>Sạc miễn phí đến 10/02/2029</li>
      </ul></div>
      <p>📞 Liên hệ ngay để nhận ưu đãi!</p>
      <div><a class="button">ĐẶT CỌC NGAY</a></div>
      <p>0355114236</p>
    </div>
    <p>Không phải ưu đãi sản phẩm</p>
    """
    page = parse_page(f"{SITE}/vinfast-vf-2/", raw.encode())

    assert page["promotions"] == [
        "Ưu đãi VF 2:",
        "Đặt cọc 50 triệu",
        "Giảm 6% cho Công an",
        "Sạc miễn phí đến 10/02/2029",
    ]
    markdown = to_markdown(page)
    assert "## Chương trình khuyến mại" in markdown
    assert "- Đặt cọc 50 triệu" in markdown
    assert "- Sạc miễn phí đến 10/02/2029" in markdown
    assert "Giảm 5%" not in markdown
    assert "ĐẶT CỌC NGAY" not in markdown


def test_spec_table_keeps_units_headers_and_notes_inside_section() -> None:
    raw = """
    <div class="the-content-box" id="thong_so">
      <div><h2>Thông Số VF 2</h2></div>
      <div><table><tbody>
        <tr><td><p>HẠNG MỤC</p></td><td><p>THÔNG SỐ KỸ THUẬT</p></td></tr>
        <tr><td>Quãng đường</td><td>210 km theo NEDC</td></tr>
        <tr><td>Chế độ lái</td><td>Eco | Normal</td></tr>
      </tbody></table><p>Thông số dự kiến.</p></div>
    </div>
    <div><h4>VINFAST VIỆT NAM</h4><img src="/wp-content/uploads/phone.png"></div>
    """
    page = parse_page(f"{SITE}/vinfast-vf-2/", raw.encode())
    section = page["sections"]["thong_so"]

    assert section["tables"] == [
        [
            ["HẠNG MỤC", "THÔNG SỐ KỸ THUẬT"],
            ["Quãng đường", "210 km theo NEDC"],
            ["Chế độ lái", "Eco | Normal"],
        ]
    ]
    assert section["paragraphs"] == ["Thông số dự kiến."]
    assert section["images"] == []
    markdown = to_markdown(page)
    assert "| HẠNG MỤC | THÔNG SỐ KỸ THUẬT |\n| --- | --- |" in markdown
    assert "| Quãng đường | 210 km theo NEDC |" in markdown
    assert r"| Chế độ lái | Eco \| Normal |" in markdown
    assert "VINFAST VIỆT NAM" not in markdown


def test_spec_table_expands_merged_variant_headers() -> None:
    raw = """
    <h2>Thông Số VF 9</h2>
    <table>
      <tr><th rowspan="2">Hạng mục</th><th colspan="2">Thông số</th></tr>
      <tr><th>Eco</th><th>Plus</th></tr>
      <tr><td>Công suất</td><td>100 kW</td><td>150 kW</td></tr>
    </table>
    """
    page = parse_page(f"{SITE}/vinfast-vf-9/", raw.encode())

    assert page["sections"]["thong_so"]["tables"] == [
        [
            ["Hạng mục", "Thông số", "Thông số"],
            ["Hạng mục", "Eco", "Plus"],
            ["Công suất", "100 kW", "150 kW"],
        ]
    ]
    assert "| Công suất | 100 kW | 150 kW |" in to_markdown(page)


def test_image_only_specs_are_referenced_in_markdown() -> None:
    raw = """
    <div class="the-content-box" id="thong_so">
      <h2>Thông Số VF 8</h2>
      <img data-src="/wp-content/uploads/specs.jpg">
    </div>
    <img src="/wp-content/uploads/other-car.jpg">
    """
    page = parse_page(f"{SITE}/vinfast-vf-8/", raw.encode())
    markdown = to_markdown(page)

    assert page["sections"]["thong_so"]["images"] == [f"{SITE}/wp-content/uploads/specs.jpg"]
    assert "chưa OCR" in markdown
    assert f"![Thông số kỹ thuật 1]({SITE}/wp-content/uploads/specs.jpg)" in markdown
    assert "other-car.jpg" not in markdown


def test_price_table_in_markdown_keeps_conditions() -> None:
    raw = PAGE.replace(
        "</table>",
        "</table><p>Giá trên đã bao gồm VAT<br>Giá xe chưa bao gồm các tuỳ chọn<br>"
        "(*) Mức giá ưu đãi mang tính chất tham khảo.</p>",
    )
    page = parse_page(f"{SITE}/vinfast-vf-9/", raw.encode())
    markdown = to_markdown(page)

    assert page["price_notes"] == [
        "Giá trên đã bao gồm VAT",
        "Giá xe chưa bao gồm các tuỳ chọn",
        "(*) Mức giá ưu đãi mang tính chất tham khảo.",
    ]
    assert "| VF 9 Eco | 1.348.000.000 VND | 1.226.680.000 VND |" in markdown
    assert "Giá xe chưa bao gồm các tuỳ chọn" in markdown
    assert "(*) Mức giá ưu đãi mang tính chất tham khảo." in markdown


def test_navigation_headings_do_not_reset_car_section() -> None:
    raw = f"<h2>An Toàn VF 9</h2><nav><h2>Menu</h2></nav><p>{BODY}</p>"
    page = parse_page(f"{SITE}/vinfast-vf-9/", raw.encode())

    assert page["sections"]["an_toan"]["paragraphs"] == [BODY]


def test_green_page_nested_heading_keeps_overview_and_technical_tables() -> None:
    raw = f"""
    <div class="the-content-box" id="tong_quan">
      <div><h2>Tổng Quan VinFast Herio Green</h2></div>
      <div class="the-content-text">
        <h2>VinFast Herio Green – Xe điện cho người mới</h2>
        <p>{BODY}</p>
        <ul><li>Sạc nhanh DC trong 33 phút</li><li>Pin 37,23 kWh</li></ul>
        <h3>2. Thông Số Kỹ Thuật Herio Green</h3>
        <table><tr><th>Danh mục</th><th>Thông số chi tiết</th></tr>
        <tr><td>Công suất</td><td>100 kW</td></tr></table>
        <h3>3. Nội thất</h3>
        <table><tr><th>Trang bị</th><th>Chi tiết</th></tr>
        <tr><td>Ghế</td><td>Chỉnh cơ</td></tr></table>
      </div>
    </div>
    <h2>Nội dung ngoài sản phẩm</h2><p>{BODY} Ngoài phạm vi.</p>
    """
    page = parse_page(f"{SITE}/vinfast-herio-green/", raw.encode())
    section = page["sections"]["tong_quan"]
    assert BODY in section["paragraphs"]
    assert len(section["tables"]) == 2
    markdown = to_markdown(page)
    assert "| Công suất | 100 kW |" in markdown
    assert "| Ghế | Chỉnh cơ |" in markdown
    assert "Sạc nhanh DC trong 33 phút" in markdown
    assert "Pin 37,23 kWh" in markdown
    assert "Ngoài phạm vi" not in markdown


def test_calculator_tables_are_excluded_from_product_content() -> None:
    raw = f"""
    <div class="the-content-box" id="tong_quan">
      <h2>Tổng Quan</h2>
      <div class="automotive_longvietweb">
        <div><h4>Dự toán chi phí</h4>
        <table><tr><td>Tổng dự toán</td><td>0 VNĐ</td></tr></table></div>
      </div>
      <h2>VinFast Minio Green</h2><p>{BODY}</p>
      <table><tr><th>Thông số</th><th>Giá trị</th></tr>
      <tr><td>Pin</td><td>14,7 kWh</td></tr></table>
    </div>
    """
    page = parse_page(f"{SITE}/vinfast-minio-green/", raw.encode())
    assert len(page["sections"]["tong_quan"]["tables"]) == 1
    markdown = to_markdown(page)
    assert "| Pin | 14,7 kWh |" in markdown
    assert "Tổng dự toán" not in markdown


@pytest.mark.parametrize(
    "url",
    ["http://vinfastvn.vn/vinfast-vf-9/", "https://example.com/vf-9/", "https://vinfastvn.vn/"],
)
def test_page_slug_rejects_urls_outside_site(url: str) -> None:
    with pytest.raises(ValueError):
        page_slug(url)


@pytest.fixture
def robots() -> RobotFileParser:
    rules = RobotFileParser()
    rules.parse(["User-agent: *", "Allow: /"])
    return rules


def product_response(products, total_pages="1"):
    response = io.BytesIO(json.dumps(products).encode())
    response.headers = {"X-WP-TotalPages": total_pages} if total_pages is not None else {}
    return response


def test_discover_urls_reads_all_pages_and_deduplicates(monkeypatch, robots) -> None:
    pages = [
        [{"permalink": f"{SITE}/vinfast-vf-9/?ref=home"}, {"permalink": f"{SITE}/vinfast-vf-8/"}],
        [{"permalink": f"{SITE}/vinfast-vf-9/"}, {"permalink": f"{SITE}/vinfast-herio-green/"}],
    ]
    requests, delays = [], []

    def open_page(request, timeout):
        requests.append(request.full_url)
        return product_response(pages[len(requests) - 1], total_pages="2")

    monkeypatch.setattr(vinfastvn, "urlopen", open_page)
    monkeypatch.setattr(vinfastvn.time, "sleep", delays.append)

    assert discover_urls(robots) == [
        f"{SITE}/vinfast-vf-9/",
        f"{SITE}/vinfast-vf-8/",
        f"{SITE}/vinfast-herio-green/",
    ]
    assert requests == [
        f"{PRODUCTS_API}?per_page=100&page=1",
        f"{PRODUCTS_API}?per_page=100&page=2",
    ]
    assert delays == [vinfastvn.DELAY_SECONDS]


def test_discover_urls_obeys_robots_before_request(monkeypatch) -> None:
    robots = RobotFileParser()
    robots.parse(["User-agent: *", "Disallow: /wp-json/"])
    monkeypatch.setattr(vinfastvn, "urlopen", lambda *a, **kw: pytest.fail("Không được gọi API"))

    with pytest.raises(ValueError, match="robots.txt"):
        discover_urls(robots)


@pytest.mark.parametrize(
    ("products", "total_pages"),
    [
        ({"error": "API unavailable"}, "1"),
        ([{"permalink": f"{SITE}/vinfast-vf-9/"}], None),
        ([{"name": "VF 9"}], "1"),
        ([{"permalink": "https://example.com/vinfast-vf-9/"}], "1"),
        ([], "0"),
    ],
)
def test_discover_urls_rejects_invalid_source(monkeypatch, robots, products, total_pages) -> None:
    monkeypatch.setattr(
        vinfastvn, "urlopen", lambda *a, **kw: product_response(products, total_pages)
    )

    with pytest.raises(ValueError):
        discover_urls(robots)


def test_list_urls_saves_json_without_fetching_car_pages(
    monkeypatch, robots, tmp_path, capfd
) -> None:
    urls = [f"{SITE}/vinfast-vf-9/", f"{SITE}/vinfast-vf-8/"]
    monkeypatch.setattr(vinfastvn, "load_robots", lambda: robots)
    monkeypatch.setattr(
        vinfastvn,
        "urlopen",
        lambda *a, **kw: product_response([{"permalink": url} for url in urls]),
    )
    monkeypatch.setattr(vinfastvn, "fetch", lambda url: pytest.fail("Không được tải trang xe"))
    monkeypatch.setattr(vinfastvn, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    output = tmp_path / "urls"

    assert vinfastvn.main(["--list-urls", "--out", str(output)]) == 0
    assert json.loads(capfd.readouterr().out) == urls
    assert json.loads((output / "car_urls.json").read_text()) == urls
    assert not (tmp_path / "raw").exists()


@pytest.mark.parametrize("automatic", [True, False])
def test_scrape_uses_discovered_or_explicit_urls(monkeypatch, robots, tmp_path, capfd, automatic):
    urls = [f"{SITE}/vinfast-vf-9/", f"{SITE}/vinfast-vf-8/"]
    fetched = []

    def fetch_page(url):
        fetched.append(url)
        return PAGE.encode()

    monkeypatch.setattr(vinfastvn, "load_robots", lambda: robots)
    if automatic:
        monkeypatch.setattr(
            vinfastvn,
            "urlopen",
            lambda *a, **kw: product_response([{"permalink": url} for url in urls]),
        )
    else:
        monkeypatch.setattr(
            vinfastvn, "discover_urls", lambda robots: pytest.fail("Không cần lấy danh sách")
        )
    monkeypatch.setattr(vinfastvn, "fetch", fetch_page)
    monkeypatch.setattr(vinfastvn.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(vinfastvn, "get_settings", lambda: SimpleNamespace(data_dir=tmp_path))
    output = tmp_path / "cars"
    args = [] if automatic else urls

    assert vinfastvn.main([*args, "--out", str(output)]) == 0
    assert fetched == urls
    assert (output / "car_urls.json").exists() == automatic
    for url in urls:
        slug = page_slug(url)
        page = json.loads((output / slug / "sections.json").read_text())
        assert page["source_uri"] == url
        assert page["sections"]["tong_quan"]["paragraphs"] == [BODY]
        assert (tmp_path / "raw" / "vinfastvn" / f"vinfastvn-{slug}.html").read_text() == PAGE
        markdown = (tmp_path / "raw" / "vinfastvn" / f"vinfastvn-{slug}.md").read_text()
        assert f"Nguồn: {url}" in markdown
        assert BODY in markdown
        assert markdown == (output / slug / "sections.md").read_text()
