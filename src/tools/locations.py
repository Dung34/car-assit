"""Tìm showroom, xưởng dịch vụ, trạm sạc, trạm đổi pin gần vị trí người dùng hoặc một khu vực.

Không gọi geocoding ngoài. Khu vực → tâm ước lượng từ chính dữ liệu locator: tìm tên tỉnh trong chữ
người dùng (tên suy từ địa chỉ nguồn, view `location_province_names`), rồi các điểm có tên/địa chỉ
chứa phần còn lại (không dấu, nguyên từ); tâm = trung vị tọa độ các điểm đó. Sau đó sắp mọi điểm
của loại cần tìm theo khoảng cách tới tâm. Khoảng cách là đường chim bay.
"""

from __future__ import annotations

import re

from src.domain.catalog import resolve_model
from src.domain.locations import LOCATION_GROUPS
from src.domain.tools import ToolResult, ToolSource
from src.tools.common import need, no_data

_KINDS = {
    "showroom": "showrooms",
    "workshop": "service_workshops",
    "charging": "charging_stations",
    "battery_swap": "battery_swap_stations",
}
UNAVAILABLE_CHARGING = ("INACTIVE", "OUTOFSERVICE", "UNAVAILABLE")  # BUSY vẫn dùng được
MIN_PROVINCE_SHARE = 0.6  # Không nêu tỉnh: tỉnh nhiều điểm khớp nhất phải chiếm ≥60%, không thì hỏi
# Từ chỉ cấp hành chính ở đầu/cuối khu vực; giữ khi theo sau là số ("quận 1")
_PREFIX = re.compile(
    r"^(gan|khu vuc|quan|huyen|phuong|xa|thi xa|thi tran|thanh pho|tp|tinh|q|p)(\s+(?=\D)|$)"
)
_SUFFIX = re.compile(r"(^|\s+)(thanh pho|tp|tinh)$")
_HOUSE_NUMBER = re.compile(r"^(so\s+)?\d+[a-z]?(\s+|$)")
MAPS_PREFIX = "https://www.google.com/maps/"
COARSE_LOCATION_M = 1000  # Sai số lớn hơn: vị trí trình duyệt có thể lệch sang quận khác


def area_term(key: str, province_key: str | None) -> str:
    """Phần khu vực nhỏ hơn tỉnh: bỏ tên tỉnh và từ chỉ cấp hành chính ở hai đầu."""
    if province_key:
        key = re.sub(rf"\b{re.escape(province_key)}\b", " ", key)
    key = " ".join(key.split())
    while (stripped := _SUFFIX.sub("", _PREFIX.sub("", key))) != key:
        key = stripped
    return key


class FindLocation:
    def __init__(self, store):
        self.store = store

    def run(self, args, ctx):
        segment = args.vehicle_segment
        if ctx.filters and (ctx.filters.model or ctx.filters.vehicle_group):
            catalog = ctx.catalog
            resolved = resolve_model(ctx.filters.model or "", catalog)
            vehicle = next((v for v in catalog if v["model"] == resolved), None)
            selected_group = vehicle["group"] if vehicle else ctx.filters.vehicle_group
            if selected_group:
                expected = "bus" if selected_group == "E-BUS" else "car"
                if segment and segment not in (
                    {"car", "car_partner"} if expected == "car" else {"bus"}
                ):
                    return no_data("Loại địa điểm không phù hợp bộ lọc xe của câu hỏi")
                segment = segment or expected
        kinds = list(dict.fromkeys(args.kinds))
        segments = sorted(
            {v for k in kinds if k != "battery_swap" for v in LOCATION_GROUPS[_KINDS[k]].values()}
        )
        if segments and not segment:
            return need("vehicle_segment", result={"choices": {"vehicle_segment": segments}})
        codes = {
            kind: [
                code
                for code, value in LOCATION_GROUPS[_KINDS[kind]].items()
                if value == ("battery_swap" if kind == "battery_swap" else segment)
            ]
            for kind in kinds
        }
        if not any(codes.values()):
            return need("vehicle_segment", result={"choices": {"vehicle_segment": segments}})

        if args.near_me:
            if ctx.user_location is None:
                ctx.location_requested = True  # Giao diện hiện nút chia sẻ vị trí
                return need(
                    "user_location",
                    result={
                        "hint": "Giao diện đã hiện nút để người dùng chia sẻ vị trí hiện tại; "
                        "hoặc người dùng nêu khu vực (tỉnh, quận/phường, tên đường)"
                    },
                )
            center, province_id = ctx.user_location, None
            area = {"basis": "user_location"}
            warnings = ["Khoảng cách tính từ vị trí người dùng chia sẻ, theo đường chim bay"]
            accuracy = ctx.user_location_accuracy_m
            if accuracy is not None and accuracy > COARSE_LOCATION_M:
                area["accuracy_km"] = round(accuracy / 1000, 1)
                warnings.append(
                    f"Vị trí trình duyệt chỉ chính xác trong khoảng {area['accuracy_km']} km "
                    "(máy không có GPS thường định vị theo mạng), kết quả có thể lệch khu vực; "
                    "mời người dùng nhập khu vực (vd. quận/huyện, tên đường) để tìm đúng hơn"
                )
        elif args.area:
            found = self._area(args.area, ctx)
            if isinstance(found, ToolResult):
                return found
            center, province_id, area, warnings = found
        else:
            return need("area")

        items, sources = [], []
        exclude = () if args.include_unavailable else UNAVAILABLE_CHARGING
        for kind, kind_codes in codes.items():
            if not kind_codes:
                warnings.append(f"Không có loại địa điểm {kind} cho nhóm xe {segment}")
                continue
            rows = self.store.nearby_locations(
                kind_codes,
                center,
                province_id=province_id,
                exclude_charging=exclude if kind == "charging" else (),
                limit=args.limit,
                timeout_s=ctx.remaining(),
            )
            for row in rows:
                item, source = self._item(kind, row)
                items.append(item)
                sources.append(source)
                # Một điểm có thể vừa là showroom vừa là xưởng: khóa theo cả loại
                ctx.locations[f"{kind}|{item['ref']}"] = item | {
                    "distance_basis": area["basis"],
                    "source_url": row["source_url"],
                }
        if "charging" in codes and exclude:
            warnings.append("Đã bỏ trạm sạc đang ngừng hoạt động, hỏng hoặc không khả dụng")
        warnings.append("Trạng thái tại ngày thu thập dữ liệu, không phải trạng thái trực tiếp")
        return ToolResult(
            status="ok" if items else "no_data",
            result={"area": area, "locations": items},
            sources=sources,
            warnings=warnings,
        )

    def _area(self, text: str, ctx):
        """(tâm, mã tỉnh lọc kết quả, mô tả khu vực, cảnh báo) hoặc ToolResult cần hỏi lại."""
        key, provinces = self.store.match_provinces(text, timeout_s=ctx.remaining())
        if not key:
            return need("area")
        province = provinces[0] if provinces else None
        term = area_term(key, province["name_key"] if province else None)
        province_id = province["province_id"] if province else None
        if not province and not term:  # Chỉ có từ chung như "gần", "phường"
            return need("area")
        if province and not term:
            groups = self.store.area_anchors(None, province_id, timeout_s=ctx.remaining())
        else:
            groups = self.store.area_anchors(term, province_id, timeout_s=ctx.remaining())
            shorter = _HOUSE_NUMBER.sub("", term)
            if not groups and shorter and shorter != term:  # Không có điểm ở đúng số nhà
                term = shorter
                groups = self.store.area_anchors(term, province_id, timeout_s=ctx.remaining())
        if not groups:
            return need(
                "area",
                result={
                    "hint": f"Không xác định được khu vực '{text}' từ địa chỉ các điểm VinFast; "
                    "hỏi lại tỉnh/thành, quận/phường hoặc tên đường gần đó"
                },
            )
        top = groups[0]
        if province is None and top["points"] < MIN_PROVINCE_SHARE * sum(
            g["points"] for g in groups
        ):
            names = self.store.province_names(
                [g["province_id"] for g in groups[:5]], timeout_s=ctx.remaining()
            )
            return need(
                "area.province",
                result={
                    "choices": {"area.province": [names.get(g["province_id"]) for g in groups[:5]]}
                },
            )
        # Tên chuẩn của tỉnh (tên nhiều điểm nhất), không phải tên người dùng gõ ("HCM", tên cũ)
        province_name = self.store.province_names(
            [top["province_id"]], timeout_s=ctx.remaining()
        ).get(top["province_id"])
        center = (top["lat"], top["lng"])
        if not term:  # Chỉ nêu tỉnh: liệt kê trong tỉnh, khoảng cách tới tâm ước lượng của tỉnh
            area = {"basis": "province", "province": province_name}
            warnings = [
                f"Chỉ nêu tỉnh/thành: sắp theo khoảng cách tới trung tâm ước lượng của "
                f"{province_name}; nêu quận/phường hoặc tên đường để tìm gần hơn"
            ]
            return center, top["province_id"], area, warnings
        area = {
            "basis": "area",
            "query": text,
            "province": province_name,
            "matched_points": top["points"],
        }
        warnings = [
            f"Vị trí khu vực ước lượng từ {top['points']} địa điểm VinFast có địa chỉ chứa "
            f"'{term}' tại {province_name}; khoảng cách là ước lượng theo đường chim bay"
        ]
        return center, None, area, warnings

    @staticmethod
    def _item(kind: str, row: dict) -> tuple[dict, ToolSource]:
        ref = f"locator:{row['source']}/{row['entity_id']}/{row['content_hash']}"
        attributes = row.get("attributes") or {}
        direction = attributes.get("get_direction")
        item = {
            "kind": kind,
            "name": row["name"],
            "address": row["address"],
            "distance_km": round(row["distance_km"], 1),
            "hours": row["hours"] or None,
            "hotline": row["hotline"],
            "service_hotline": row["service_hotline"],
            "charging_status": attributes.get("charging_status"),
            "maps_url": direction
            if isinstance(direction, str) and direction.startswith(MAPS_PREFIX)
            else None,
            "data_as_of": row["retrieved_at"],
            "ref": ref,
        }
        source = ToolSource(
            kind="locator",
            ref=ref,
            title=row["name"],
            source_uri=row["source_url"],
            locator="entity " + row["entity_id"],
            quote=f"{row['name']}: {row['address'] or ''}"[:300],
            retrieved_at=row["retrieved_at"],
        )
        return item, source
