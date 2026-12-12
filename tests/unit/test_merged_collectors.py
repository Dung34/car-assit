"""Integration regressions for the merged static and dynamic collector catalogs."""

from pathlib import Path

import pytest
import yaml

from scripts.scape.inputs import load_manifest
from scripts.scrape import main


def test_scrape_cli_exposes_all_six_groups(capsys):
    with pytest.raises(SystemExit) as result:
        main(["--help"])
    assert result.value.code == 0
    help_text = capsys.readouterr().out
    for group in ("locators", "vinfastvn", "brochures", "manuals", "warranty", "sales"):
        assert group in help_text


def test_repository_catalogs_keep_original_vf3_identities_without_duplicate_sources():
    root = Path(__file__).resolve().parents[2] / "data/manifest"
    paths = [
        root / f"{name}.yaml"
        for name in (
            "sources",
            "brochures",
            "manuals",
            "warranty_books",
            "sales_policies",
        )
    ]
    sources = [row for path in paths for row in yaml.safe_load(path.read_text())["sources"]]
    assert len({row["doc_id"] for row in sources}) == len(sources)
    checksums = [row["checksum_sha256"] for row in sources if row.get("checksum_sha256")]
    assert len(set(checksums)) == len(checksums)
    ready = {doc.doc_id: doc for path in paths for doc in load_manifest(path)}
    assert ready["vinfast-vf3-emergency-response-vi-v4"].checksum_sha256 == (
        "25720c345c53aa83e90ea2ba3f7004b070698287e52f0ff47efb16d33154d004"
    )
    assert ready["vinfast-vf3-warranty-policy-vi-v1-5"].checksum_sha256 == (
        "dcd1e2b912608650c5480e0d3340c60c376e9ee449379c18bcd91ab3512553d8"
    )
