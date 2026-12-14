"""Định vị ô bảng VLM trong lớp chữ PDF và so hai lần đọc."""

from src.ingestion.brochure.verify import TableLocator, aligned_values, zone_text
from src.ingestion.brochure.vlm import SpecRow, TableBody


def _line(y: float, *cells: tuple[float, str]) -> list:
    """Một dòng chữ: mỗi ô (x trái, chữ); mỗi từ rộng 20, cao 10 (thang 0–1000)."""
    words = []
    for x, text in cells:
        for offset, word in enumerate(text.split()):
            words.append((x + offset * 22, y, x + offset * 22 + 20, y + 10, word))
    return words


WORDS = [
    *_line(100, (100, "Thông số"), (500, "2.0Q"), (700, "2.5HEV")),
    *_line(130, (100, "Chiều dài cơ sở (mm)"), (500, "2.825"), (700, "2.825")),
    *_line(160, (100, "Công suất tối đa (kW)"), (500, "127"), (700, "160")),
    *_line(400, (100, "Ghi chú 999")),
]
COLUMNS = ["2.0Q", "2.5HEV"]


def test_number_on_label_line_and_right_column():
    locator = TableLocator(WORDS, None, COLUMNS)
    assert locator.check("Công suất tối đa (kW)", ["127", "160"], 0) == "position_ok"
    assert locator.check("Cong suat toi da (kW)", ["127", "160"], 1) == "position_ok"


def test_swapped_columns_are_detected():
    locator = TableLocator(WORDS, None, COLUMNS)
    assert locator.check("Công suất tối đa (kW)", ["160", "127"], 0) == "wrong_column"


def test_same_value_in_every_column_skips_column_check():
    locator = TableLocator(WORDS, None, COLUMNS)
    assert locator.check("Chiều dài cơ sở (mm)", ["2.825", "2.825"], 1) == "position_ok"


def test_number_from_another_row_or_missing():
    locator = TableLocator(WORDS, None, COLUMNS)
    assert locator.check("Chiều dài cơ sở (mm)", ["127", "127"], 0) == "elsewhere"
    assert locator.check("Chiều dài cơ sở (mm)", ["2.826", "2.826"], 0) == "not_in_text_layer"
    assert locator.check("Chiều dài cơ sở (mm)", ["Có", "Có"], 0) == "no_number"


def test_zone_box_limits_search_and_zone_text_keeps_lines():
    box = [90, 0, 140, 1000]  # [ymin, xmin, ymax, xmax]: chỉ hai dòng đầu
    locator = TableLocator(WORDS, box, COLUMNS)
    assert locator.check("Công suất tối đa (kW)", ["127", "160"], 0) == "elsewhere"
    assert zone_text(WORDS, box).splitlines()[0].startswith("Thông số 2.0Q")


def test_aligned_values_by_label_and_column():
    def table(*rows):
        return TableBody(
            title="",
            columns=COLUMNS,
            rows=[
                SpecRow(section="", label=label, values=values, footnote="")
                for label, values in rows
            ],
        )

    primary = table(("Công suất (kW)", ["127", "160"]), ("Mô men (Nm)", ["203", "221"]))
    other = [table(("công suất  (kW)", ["127", "161"]))]
    assert aligned_values(primary, other) == [["127", "161"], [None, None]]


def _body(columns, *rows) -> TableBody:
    return TableBody(
        title="",
        columns=columns,
        rows=[
            SpecRow(section="", label=label, values=values, footnote="") for label, values in rows
        ],
    )


def test_aligned_values_match_columns_by_name_not_position():
    primary = _body(["ECO", "PLUS"], ("Công suất (kW)", ["150", "170"]))
    swapped = _body(["PLUS", "ECO"], ("Công suất (kW)", ["170", "150"]))
    assert aligned_values(primary, [swapped]) == [["150", "170"]]
    longer = _body(["VF 7 Plus", "VF 7 Eco"], ("Công suất (kW)", ["170", "150"]))
    assert aligned_values(primary, [longer]) == [["150", "170"]]


def test_aligned_values_unmatched_columns_or_short_rows_are_not_compared():
    primary = _body(["ECO", "PLUS"], ("Công suất (kW)", ["150", "170"]))
    renamed = _body(["Bản 1", "Bản 2"], ("Công suất (kW)", ["170", "150"]))
    assert aligned_values(primary, [renamed]) == [[None, None]]
    short = _body(["ECO", "PLUS"], ("Công suất (kW)", ["170"]))
    assert aligned_values(primary, [short]) == [[None, None]]
    ambiguous = _body(["Plus", "Plus"], ("Công suất (kW)", ["170", "171"]))
    assert aligned_values(primary, [ambiguous]) == [[None, None]]


def test_swapped_reads_are_not_voted_into_wrong_columns():
    """Ba lần đọc cùng giá trị nhưng một lần đảo thứ tự cột: vẫn bỏ phiếu đúng theo tên cột."""
    from src.ingestion.brochure.pipeline import _settle

    primary = _body(["ECO", "PLUS"], ("Công suất (kW)", ["150", "170"]))
    reads = [
        _body(["PLUS", "ECO"], ("Công suất (kW)", ["170", "150"])),
        _body(["ECO", "PLUS"], ("Công suất (kW)", ["150", "170"])),
    ]
    aligned = [aligned_values(primary, [read]) for read in reads]
    for column, raw in enumerate(["150", "170"]):
        others = [read[0][column] for read in aligned]
        assert _settle(raw, others, "x", ["150", "170"], column, None)[:2] == (raw, "agree")


def test_label_tie_prefers_line_with_fewer_extra_words():
    words = [
        *_line(100, (100, "Thông số"), (500, "2.0Q"), (700, "2.5HEV")),
        *_line(130, (100, "Công suất (kW) hp/rpm"), (500, "184/6000"), (700, "184/6000")),
        *_line(160, (100, "Công suất (kW)"), (500, "100"), (700, "100")),
    ]
    locator = TableLocator(words, None, COLUMNS)
    assert locator.check("Công suất (kW)", ["100", "100"], 0) == "position_ok"


def test_side_by_side_tables_use_nearest_header_to_the_right():
    words = [
        *_line(
            100, (20, "Mục"), (200, "Lux"), (300, "Pre"), (520, "Mục"), (700, "Lux"), (800, "Pre")
        ),
        *_line(
            130,
            (20, "Phanh"),
            (200, "Đĩa"),
            (300, "Đĩa"),
            (520, "Camera lùi"),
            (700, "360"),
            (800, "Có"),
        ),
    ]
    locator = TableLocator(words, None, ["Lux", "Pre"])
    assert locator.check("Camera lùi", ["360", "Có"], 0) == "position_ok"
    assert locator.check("Camera lùi", ["Có", "360"], 1) == "wrong_column"


def test_value_printed_once_under_one_column_is_not_shared():
    words = [
        *_line(100, (100, "Mục"), (500, "Lux"), (700, "Pre")),
        *_line(130, (100, "Công suất hp/rpm"), (495, "184/6000")),
        *_line(160, (100, "Chiều dài cơ sở"), (595, "2825")),  # ô gộp: in giữa hai cột
    ]
    locator = TableLocator(words, None, ["Lux", "Pre"])
    assert locator.check("Công suất hp/rpm", ["184/6000", "184/6000"], 0) == "position_ok"
    assert locator.check("Công suất hp/rpm", ["184/6000", "184/6000"], 1) == "wrong_column"
    assert locator.check("Chiều dài cơ sở", ["2825", "2825"], 1) == "position_ok"


def test_merged_cell_uses_center_of_whole_phrase():
    words = [
        *_line(100, (100, "Mục"), (500, "Lux"), (700, "Pre")),
        *_line(130, (100, "Túi khí rèm"), (560, "Có/With (2)")),  # cụm 560–602, tâm 581
    ]
    locator = TableLocator(words, None, ["Lux", "Pre"])
    assert locator.check("Túi khí rèm", ["Có/With (2)", "Có/With (2)"], 0) == "position_ok"


def test_phrase_stops_at_neighbouring_cell():
    words = [
        *_line(100, (100, "Mục"), (500, "Lux"), (700, "Pre")),
        *_line(130, (100, "Thời gian sạc"), (480, "25 phút (10%)"), (680, "28 phút (10%)")),
    ]
    locator = TableLocator(words, None, ["Lux", "Pre"])
    assert locator.check("Thời gian sạc", ["25 phút (10%)", "28 phút (10%)"], 0) == "position_ok"
    assert locator.check("Thời gian sạc", ["25 phút (10%)", "28 phút (10%)"], 1) == "position_ok"


def test_every_number_of_a_cell_must_sit_under_its_column():
    """150/228 ghép số của ô ECO với số của ô PLUS: đủ số trên dòng nhưng sai cột."""
    words = [
        *_line(100, (100, "Mục"), (500, "ECO"), (700, "PLUS")),
        *_line(130, (100, "Mô men xoắn"), (500, "150/201"), (700, "170/228")),
    ]
    locator = TableLocator(words, None, ["ECO", "PLUS"])
    assert locator.check("Mô men xoắn", ["150/201", "170/228"], 0) == "position_ok"
    assert locator.check("Mô men xoắn", ["150/228", "170/228"], 0) == "wrong_column"
    assert locator.check("Mô men xoắn", ["150/201", "170/201"], 1) == "wrong_column"
