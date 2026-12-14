"""Đối chiếu ô bảng VLM với lớp chữ PDF theo vị trí, và giữa hai lần đọc. Không gọi model.

Trang có lớp chữ: ký tự lấy từ PDF là chuẩn; VLM chỉ quyết định cấu trúc. Một ô chỉ được coi là
đúng khi mọi số của nó nằm trên dòng của nhãn hàng (± nửa dòng) và gần tiêu đề cột của nó nhất.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from src.ingestion.brochure.pages import Word
from src.ingestion.brochure.vlm import TableBody

NUMBER = re.compile(r"[0-9]+(?:[.,][0-9]+)*")
BOX_MARGIN = 15  # Thang 0–1000; box VLM thường khoanh hơi chặt
MIN_LABEL_MATCH = 0.5  # Tỉ lệ từ của nhãn phải có trên dòng ứng viên

# position_ok: số nằm đúng dòng nhãn (và đúng cột khi xác định được cột)
# wrong_column: đúng dòng nhưng gần tiêu đề cột khác hơn → nghi lệch cột
# elsewhere: số có trên trang nhưng không thấy trên dòng nhãn → nghi lệch hàng hoặc nhãn lạ
# not_in_text_layer: lớp chữ không có số này → VLM đọc sai hoặc số nằm trong ảnh
# image_unverified: trang không có lớp chữ; xem thêm `reads` (so hai lần đọc)
# no_number: ô chữ (Có, LFP, Halogen...)
Check = Literal[
    "position_ok", "wrong_column", "elsewhere", "not_in_text_layer", "image_unverified", "no_number"
]
# Cách chốt giá trị ô khi có nhiều lần đọc:
# single: chỉ một lần đọc · agree: các lần đọc giống nhau · text_layer: khác nhau, chọn giá trị
# đúng vị trí trong lớp chữ · voted: trang ảnh, 3 lần đọc, chọn giá trị đa số · differ / conflict:
# khác nhau và không phân xử được (giữ lần phóng to, các giá trị khác ở `alternatives`).
Reads = Literal["single", "agree", "text_layer", "voted", "differ", "conflict"]


def fold(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def same_value(a: str, b: str) -> bool:
    """Hai lần đọc cùng giá trị: bỏ qua hoa/thường và khoảng trắng ("175 / 75R16" = "175/75R16")."""
    return re.sub(r"\s+", "", fold(a)) == re.sub(r"\s+", "", fold(b))


def tokens(text: str) -> set[str]:
    """Từ để khớp nhãn/tiêu đề: bỏ dấu, vì VLM và lớp chữ có thể lệch dấu."""
    plain = unicodedata.normalize("NFD", fold(text).replace("đ", "d"))
    plain = "".join(char for char in plain if not unicodedata.combining(char))
    return set(re.findall(r"\w+", plain))


@dataclass
class _Line:
    y: float
    height: float
    words: list[Word]

    @property
    def tokens(self) -> set[str]:
        return tokens(" ".join(word[4] for word in self.words))


def lines_of(words: list[Word]) -> list[_Line]:
    """Gom từ thành dòng theo tâm y; dòng sắp từ trên xuống, từ trong dòng sắp trái → phải."""
    lines: list[_Line] = []
    for word in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        y, height = (word[1] + word[3]) / 2, word[3] - word[1]
        if lines and abs(y - lines[-1].y) <= 0.5 * max(height, lines[-1].height):
            lines[-1].words.append(word)
        else:
            lines.append(_Line(y, height, [word]))
    for line in lines:
        line.words.sort(key=lambda w: w[0])
    return lines


def words_in(words: list[Word], box: list[int]) -> list[Word]:
    y0, x0, y1, x1 = box
    return [
        word
        for word in words
        if x0 - BOX_MARGIN <= (word[0] + word[2]) / 2 <= x1 + BOX_MARGIN
        and y0 - BOX_MARGIN <= (word[1] + word[3]) / 2 <= y1 + BOX_MARGIN
    ]


def zone_text(words: list[Word], box: list[int]) -> str:
    """Lớp chữ trong vùng, theo dòng; gửi kèm lần đọc phóng to."""
    return "\n".join(" ".join(w[4] for w in line.words) for line in lines_of(words_in(words, box)))


class TableLocator:
    """Định vị nhãn hàng, tiêu đề cột và số của một bảng trong lớp chữ của vùng chứa nó."""

    def __init__(self, page_words: list[Word], box: list[int] | None, columns: list[str]):
        self.lines = lines_of(words_in(page_words, box) if box else page_words)
        self.page_numbers = {n for word in page_words for n in NUMBER.findall(word[4])}
        self.headers = self._headers(columns) if len(columns) > 1 else []

    def _best_line(self, text: str) -> int | None:
        """Dòng khớp nhãn nhất; chỉ ghép với dòng kế khi không dòng đơn nào đạt (nhãn hai dòng).

        Hoà điểm thì chọn dòng ít từ thừa hơn: nhãn "Công suất (kW)" của động cơ điện không bị
        gán vào dòng "Công suất (kW) hp/rpm" của động cơ xăng.
        """
        wanted = tokens(text)
        if not wanted:
            return None
        for window in (1, 2):
            best, best_key = None, None
            for index in range(len(self.lines)):
                found = set().union(*(line.tokens for line in self.lines[index : index + window]))
                score = len(wanted & found) / len(wanted)
                key = (score, -len(found - wanted))
                if score >= MIN_LABEL_MATCH and (best_key is None or key > best_key):
                    best, best_key = index, key
            if best is not None:
                return best
        return None

    def _headers(self, columns: list[str]) -> list[tuple[float, list[float]]]:
        """Mọi cụm tiêu đề cột (y, tâm x từng cột) trong vùng.

        Mỗi tên cột phải khớp đủ một cụm từ liên tiếp, các cột theo thứ tự trái → phải. Hai bảng
        đặt cạnh nhau cho hai cụm trên cùng một dòng.
        """
        wanted = [(tokens(column), len(column.split())) for column in columns]
        if any(not want or size == 0 for want, size in wanted):
            return []
        headers = []
        for line in self.lines:
            words = line.words
            spans = []  # Theo cột: tâm x của mọi cụm khớp đủ tên cột trên dòng này
            for want, size in wanted:
                spans.append(
                    [
                        sum((w[0] + w[2]) / 2 for w in words[i : i + size]) / size
                        for i in range(len(words) - size + 1)
                        if tokens(" ".join(w[4] for w in words[i : i + size])) == want
                    ]
                )
            for first in spans[0]:
                centers = [first]
                for later in spans[1:]:
                    following = [x for x in later if x > centers[-1]]
                    if not following:
                        break
                    centers.append(following[0])
                if len(centers) == len(columns):
                    headers.append((line.y, centers))
        return headers

    def _column_x(self, row: _Line, label: str) -> list[float] | None:
        """Cụm tiêu đề cột của hàng: phía trên hàng, bên phải nhãn và gần nhãn nhất."""
        wanted = tokens(label)
        label_x = min((w[0] for w in row.words if tokens(w[4]) & wanted), default=None)
        if label_x is None:
            return None
        candidates = [
            centers
            for y, centers in self.headers
            if y <= row.y + row.height and centers[0] > label_x
        ]
        return min(candidates, key=lambda centers: centers[0] - label_x, default=None)

    def check(self, label: str, values: list[str], column: int) -> Check:
        raw = values[column]
        numbers = NUMBER.findall(raw)
        if not numbers:
            return "no_number"
        row = self._best_line(label)
        if row is not None:
            line = self.lines[row]
            near = [
                w
                for other in self.lines
                if abs(other.y - line.y) <= 1.5 * max(line.height, other.height)
                for w in other.words
            ]
            found = [w for w in near if set(NUMBER.findall(w[4])) & set(numbers)]
            if {n for w in found for n in NUMBER.findall(w[4])} >= set(numbers):
                column_x = self._column_x(line, label)
                if column_x is None:
                    return "position_ok"  # Không xác định được cột
                xs = [
                    _phrase_center(w, near, raw)
                    for w in found
                    if NUMBER.findall(w[4])[0] == numbers[0]
                ]
                nearest = {
                    min(range(len(column_x)), key=lambda i: abs(column_x[i] - x)) for x in xs
                }
                if len(set(map(fold, values))) == 1:
                    # Mọi cột cùng giá trị: hợp lệ nếu số in ở từng cột hoặc một lần nằm giữa các
                    # cột (ô gộp). In một lần sát một cột → các cột khác là VLM tự điền.
                    spacing = min(b - a for a, b in zip(column_x, column_x[1:], strict=False))
                    if len(xs) != 1 or abs(column_x[min(nearest)] - xs[0]) > spacing / 4:
                        return "position_ok"
                    return "position_ok" if column in nearest else "wrong_column"
                # Từng số phải in dưới cột này (hoặc cột cùng giá trị): "150/228" ghép số của
                # hai ô cạnh nhau thì đủ số trên dòng nhưng 228 nằm ở cột khác.
                for number in set(numbers):
                    columns = {
                        min(range(len(column_x)), key=lambda i: abs(column_x[i] - x))
                        for x in (
                            _phrase_center(w, near, raw)
                            for w in found
                            if number in NUMBER.findall(w[4])
                        )
                    }
                    if column not in columns and not any(
                        i < len(values) and fold(values[i]) == fold(raw) for i in columns
                    ):
                        return "wrong_column"
                return "position_ok"
        return "elsewhere" if set(numbers) <= self.page_numbers else "not_in_text_layer"


def _phrase_center(word: Word, near: list[Word], raw: str) -> float:
    """Tâm x của cả cụm giá trị chứa `word` (vd. "Có/With (2)"), không chỉ của từ chứa số.

    Mở rộng sang hai bên trên cùng dòng, dừng ở từ không thuộc giá trị (vd. "28" của ô bên
    cạnh) hoặc khoảng trống lớn, để không nối sang ô khác cùng dạng chữ.
    """
    wanted = tokens(raw)
    height = word[3] - word[1]
    same_line = sorted(
        (w for w in near if abs((w[1] + w[3]) / 2 - (word[1] + word[3]) / 2) <= height),
        key=lambda w: w[0],
    )
    if word not in same_line:
        return (word[0] + word[2]) / 2

    def belongs(w: Word) -> bool:
        return tokens(w[4]) <= wanted  # Dấu câu (không có từ) cũng thuộc cụm

    left = right = same_line.index(word)
    while (
        left > 0
        and belongs(same_line[left - 1])
        and same_line[left][0] - same_line[left - 1][2] <= 2 * height
    ):
        left -= 1
    while (
        right + 1 < len(same_line)
        and belongs(same_line[right + 1])
        and same_line[right + 1][0] - same_line[right][2] <= 2 * height
    ):
        right += 1
    return (same_line[left][0] + same_line[right][2]) / 2


def _column_map(primary: list[str], other: list[str]) -> list[int | None]:
    """Cột của lần đọc kia ứng với từng cột bảng chính, ghép theo tên (hai lần đọc có thể xếp cột
    khác thứ tự, hoặc ghi "Eco" thay cho "VF 7 Eco"). None: không ghép chắc chắn được."""
    if [fold(c) for c in primary] == [fold(c) for c in other]:
        return list(range(len(primary)))
    have = [tokens(c) for c in other]
    result: list[int | None] = []
    for want in map(tokens, primary):
        # Cùng từ, hoặc tên này chứa trọn tên kia; nhiều ứng viên thì lấy cái ít từ thừa nhất
        fits = [j for j, h in enumerate(have) if want and h and (want <= h or h <= want)]
        extra = {j: len(want ^ have[j]) for j in fits}
        best = [j for j in fits if extra[j] == min(extra.values())]
        result.append(best[0] if len(best) == 1 else None)
    for j in {j for j in result if j is not None}:
        if result.count(j) > 1:  # Hai cột chính cùng ghép vào một cột → không chắc
            result = [None if x == j else x for x in result]
    return result


def aligned_values(primary: TableBody, other: list[TableBody]) -> list[list[str | None]]:
    """Giá trị của lần đọc kia cho từng ô của bảng chính: cùng nhãn hàng, cùng tên cột.

    Hàng thiếu ô (số giá trị khác số cột) ở bất kỳ lần đọc nào: không biết ô nào thiếu → None.
    """
    rows = {}
    for table in other:
        mapping = _column_map(primary.columns, table.columns)
        for row in table.rows:
            if len(row.values) == len(table.columns):
                rows.setdefault(fold(row.label), (mapping, row.values))
    result = []
    for row in primary.rows:
        mapping, values = rows.get(fold(row.label), (None, []))
        if mapping is None or len(row.values) != len(primary.columns):
            result.append([None] * len(row.values))
        else:
            result.append([None if j is None else values[j] for j in mapping])
    return result
