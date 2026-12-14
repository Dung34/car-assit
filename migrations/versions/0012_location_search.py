"""Tìm địa điểm theo khu vực: khóa không dấu cho tên + địa chỉ, và tên tỉnh suy từ dữ liệu.

- `vn_search_key(text)`: bỏ dấu tiếng Việt (bảng `translate` sinh từ Unicode NFD), chữ thường, ký tự
  khác chữ/số thành một khoảng trắng. Là nguồn chuẩn hóa duy nhất: cột sinh, view và truy vấn đều
  gọi hàm này (DB chưa có extension `unaccent`).
- `locations.search_text`: cột sinh từ tên + địa chỉ, tự cập nhật khi import.
- `location_province_names`: mỗi `province_id` của nguồn → các tên tỉnh xuất hiện ở cuối địa chỉ
  (kể cả tên tỉnh cũ trước sáp nhập, vd. "Bình Dương" thuộc mã của TP.HCM). Import xong thì
  `PostgresLocationStore.write_many` refresh view.
"""

from alembic import op

revision = "0012_location_search"
down_revision = "0011_vehicle_images"
branch_labels = None
depends_on = None

FROM = "ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿĀāĂăĄąĆćĈĉĊċČčĎďĒēĔĕĖėĘęĚěĜĝĞğĠġĢģĤĥĨĩĪīĬĭĮįİĴĵĶķĹĺĻļĽľŃńŅņŇňŌōŎŏŐőŔŕŖŗŘřŚśŜŝŞşŠšŢţŤťŨũŪūŬŭŮůŰűŲųŴŵŶŷŸŹźŻżŽžƠơƯưǍǎǏǐǑǒǓǔǕǖǗǘǙǚǛǜǞǟǠǡǦǧǨǩǪǫǬǭǰǴǵǸǹǺǻȀȁȂȃȄȅȆȇȈȉȊȋȌȍȎȏȐȑȒȓȔȕȖȗȘșȚțȞȟȦȧȨȩȪȫȬȭȮȯȰȱȲȳẠạẢảẤấẦầẨẩẪẫẬậẮắẰằẲẳẴẵẶặẸẹẺẻẼẽẾếỀềỂểỄễỆệỈỉỊịỌọỎỏỐốỒồỔổỖỗỘộỚớỜờỞởỠỡỢợỤụỦủỨứỪừỬửỮữỰựỲỳỴỵỶỷỸỹĐđ"  # noqa: E501
TO = "aaaaaaceeeeiiiinooooouuuuyaaaaaaceeeeiiiinooooouuuuyyaaaaaaccccccccddeeeeeeeeeegggggggghhiiiiiiiiijjkkllllllnnnnnnoooooorrrrrrssssssssttttuuuuuuuuuuuuwwyyyzzzzzzoouuaaiioouuuuuuuuuuaaaaggkkoooojggnnaaaaaaeeeeiiiioooorrrruuuusstthhaaeeooooooooyyaaaaaaaaaaaaaaaaaaaaaaaaeeeeeeeeeeeeeeeeiiiioooooooooooooooooooooooouuuuuuuuuuuuuuyyyyyyyydd"  # noqa: E501
ADMIN_WORDS = r"(phuong|xa|thi tran|thi xa|quan|huyen|duong|quoc lo|khu|via he|t)\s"


def upgrade() -> None:
    op.execute(
        f"""
CREATE FUNCTION vn_search_key(value text) RETURNS text
LANGUAGE sql IMMUTABLE PARALLEL SAFE RETURNS NULL ON NULL INPUT AS $$
  SELECT btrim(regexp_replace(lower(translate(value, '{FROM}', '{TO}')), '[^a-z0-9]+', ' ', 'g'))
$$
"""
    )
    op.execute(
        "ALTER TABLE locations ADD COLUMN search_text text GENERATED ALWAYS AS "
        "(vn_search_key(name || ' ' || coalesce(address, ''))) STORED"
    )
    # Tên tỉnh = đoạn cuối địa chỉ (bỏ "Việt Nam", tiền tố tỉnh/thành phố); giữ tên chiếm ≥1% mã
    # và ≥5 điểm, bỏ đoạn là phường/xã/đường do địa chỉ thiếu tỉnh. `display`: cách viết nhiều nhất.
    op.execute(
        rf"""
CREATE MATERIALIZED VIEW location_province_names AS
WITH parts AS (
  SELECT source_admin_codes->>'province_id' AS province_id, string_to_array(address, ',') AS a
  FROM locations
  WHERE address IS NOT NULL AND source_admin_codes ? 'province_id'
), tails AS (
  SELECT province_id,
    CASE WHEN vn_search_key(a[array_length(a, 1)]) IN ('viet nam', 'vietnam', '')
      THEN a[greatest(array_length(a, 1) - 1, 1)] ELSE a[array_length(a, 1)] END AS raw
  FROM parts
), named AS (
  SELECT province_id,
    regexp_replace(btrim(raw), '^(tỉnh|thành phố|tp\.?)\s+', '', 'i') AS display,
    regexp_replace(vn_search_key(raw), '^(tinh|thanh pho|tp)\s+', '') AS name_key
  FROM tails
), counted AS (
  SELECT province_id, name_key, mode() WITHIN GROUP (ORDER BY display) AS display,
    count(*) AS points,
    sum(count(*)) OVER (PARTITION BY province_id) AS total
  FROM named WHERE name_key <> '' GROUP BY province_id, name_key
)
SELECT province_id, name_key, display, points::int AS points
FROM counted
WHERE points >= greatest(5, total * 0.01) AND length(name_key) >= 3
  AND name_key !~ '^{ADMIN_WORDS}'
"""
    )
    op.execute(
        "CREATE UNIQUE INDEX ux_location_province_names "
        "ON location_province_names (province_id, name_key)"
    )


def downgrade() -> None:
    op.execute("DROP MATERIALIZED VIEW location_province_names")
    op.execute("ALTER TABLE locations DROP COLUMN search_text")
    op.execute("DROP FUNCTION vn_search_key(text)")
