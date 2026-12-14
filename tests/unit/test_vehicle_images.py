"""Ảnh xe: chỉ màu/ngoại thất/nội thất có file; gắn theo nguồn được trích; tối đa 6."""

import pytest
from pydantic import ValidationError

from src.api.agent_service import MAX_VEHICLE_IMAGES, vehicle_images
from src.domain.documents import Document
from src.domain.structured import VehicleImage
from src.ingestion.facts.vinfastvn import vinfastvn_images
from tests.unit.fakes import InMemoryVehicleQueries
from tests.unit.tool_fixtures import row

SHA = "a" * 64
DOC = Document(
    doc_id="vinfastvn-vinfast-vf-5",
    title="VF 5",
    source_uri="https://vinfastvn.vn/vinfast-vf-5/",
    format="markdown",
    doc_type="vehicle_profile",
    model="VF 5",
    checksum_sha256=SHA,
    retrieved_at="2026-11-06T12:00:00+07:00",
)


def image_entry(name, url):
    return {
        "source_uri": url,
        "variants": [url],
        "status": "downloaded",
        "local_path": f"images/vinfast-vf-5/{name}",
        "content_type": "image/png",
        "checksum_sha256": name[0] * 64,
    }


def test_extractor_keeps_color_exterior_interior_with_files_only(tmp_path):
    folder = tmp_path / "raw/vinfastvn/images/vinfast-vf-5"
    folder.mkdir(parents=True)
    for name in ("c.png", "e.png", "s.png"):
        (folder / name).write_bytes(b"png")
    page = {
        "images": [
            image_entry("c.png", "https://x/color.png"),
            image_entry("e.png", "https://x/ext.png"),
            image_entry("s.png", "https://x/spec.png"),
            image_entry("m.png", "https://x/missing.png"),  # không có file
        ],
        "colors": [{"index": 0, "image_uri": "https://x/color.png", "label": "Màu cơ bản #fff"}],
        "sections": {
            "ngoai_that": {"images": ["https://x/ext.png", "https://x/missing.png"]},
            "noi_that": {"images": []},
            "thong_so": {"images": ["https://x/spec.png"]},
        },
    }
    rows = vinfastvn_images(DOC, page, "vf-5", tmp_path)
    assert [(r.context, r.seq) for r in rows] == [("color", 0), ("exterior", 0)]
    assert rows[0].source_locator == "https://vinfastvn.vn/vinfast-vf-5/#colors-0"
    assert rows[0].local_path == "raw/vinfastvn/images/vinfast-vf-5/c.png"


def test_extractor_accepts_images_marked_present(tmp_path):
    """Trang đã thu thập ghi "present" cho ảnh đã có trên máy; vẫn phải ra dòng ảnh."""
    folder = tmp_path / "raw/vinfastvn/images/vinfast-vf-5"
    folder.mkdir(parents=True)
    (folder / "e.png").write_bytes(b"png")
    entry = image_entry("e.png", "https://x/ext.png") | {"status": "present"}
    page = {"images": [entry], "sections": {"ngoai_that": {"images": ["https://x/ext.png"]}}}
    rows = vinfastvn_images(DOC, page, "vf-5", tmp_path)
    assert [(r.context, r.seq) for r in rows] == [("exterior", 0)]


def test_local_path_cannot_escape_data_dir():
    base = {
        "model": "VF 5",
        "context": "color",
        "seq": 0,
        "checksum_sha256": SHA,
        "content_type": "image/png",
        "source_locator": "x",
        "source_quote": "q",
    }
    with pytest.raises(ValidationError):
        VehicleImage(**base, local_path="../secret.png")
    with pytest.raises(ValidationError):
        VehicleImage(**base, local_path="/etc/passwd")


def facts():
    image = {
        "model": "VF 5",
        "line_key": "vf-5",
        "local_path": "raw/x.png",
        "content_type": "image/png",
    }
    colors = [
        row(
            f"c{n}",
            model="VF 5",
            line_key="vf-5",
            color_group=group,
            hex=hexcode,
            surcharge_vnd=surcharge,
        )
        | {"source_locator": f"u#colors-{n}"}
        for n, group, hexcode, surcharge in (
            (0, "basic", "#ffffff", None),
            (1, "basic", "#000000", None),
            (2, "advanced", None, 8_000_000),
        )
    ]
    other = row(
        "cx", model="VF 6", line_key="vf-6", color_group="basic", hex="#ff0000", surcharge_vnd=None
    ) | {"source_locator": "v#colors-0"}
    section = row("s1", model="VF 5", line_key="vf-5", section="interior", seq=0, text="Nội thất")
    images = [
        *[
            row(f"ic{n}", context="color", seq=n, checksum_sha256=f"c{n}".ljust(64, "0"), **image)
            | {"source_locator": f"u#colors-{n}"}
            for n in range(3)
        ],
        row(
            "iv",
            context="color",
            seq=0,
            checksum_sha256="d" * 64,
            **image | {"model": "VF 6", "line_key": "vf-6"},
        )
        | {"source_locator": "v#colors-0"},
        *[
            row(f"i{n}", context="interior", seq=n, checksum_sha256=str(n) * 64, **image)
            | {"source_locator": f"u#noi_that-img-{n}"}
            for n in range(2, 10)
        ],
    ]
    return InMemoryVehicleQueries(
        snapshot_id="fx",
        facts={"colors": [*colors, other], "vehicle_sections": [section], "vehicle_images": images},
    )


def refs_of(data, kind, index):
    return f"table:{kind}/" + data.facts[kind][index]["row_id"]


def test_one_cited_color_brings_every_color_of_that_line_only():
    data = facts()
    queries = data
    ref = refs_of(data, "colors", 0)
    out = vehicle_images(queries.images_for_refs("fx", [ref]), [ref], {("VF 5", "vf-5"): "VF 5"})
    assert [(o.color_group, o.hex) for o in out] == [
        ("basic", "#ffffff"),
        ("basic", "#000000"),
        ("advanced", None),
    ]
    assert [o.caption for o in out] == ["Cơ bản", "Cơ bản", "Nâng cao"]
    assert out[2].surcharge_vnd == 8_000_000 and out[0].vehicle == "VF 5"
    assert out[0].source_uri == "u"


def test_colors_are_not_capped_but_gallery_is_capped_at_six():
    data = facts()
    queries = data
    refs = [refs_of(data, "vehicle_sections", 0), refs_of(data, "colors", 1)]
    rows = queries.images_for_refs("fx", refs)
    out = vehicle_images(rows + rows, refs, {})
    assert sum(o.context == "interior" for o in out) == MAX_VEHICLE_IMAGES == 6
    assert sum(o.context == "color" for o in out) == 3
    assert len({o.image_url for o in out}) == len(out)
    assert next(o for o in out if o.context == "interior").caption == "Nội thất VF 5"


def test_uncited_or_non_image_sources_get_no_images():
    queries = facts()
    assert queries.images_for_refs("fx", ["table:prices/x", "table:colors/unknown"]) == []
