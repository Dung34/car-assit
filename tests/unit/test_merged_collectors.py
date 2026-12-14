"""Integration regressions for the merged static and dynamic collector catalogs."""

import pytest

from scripts.scrape import main


def test_scrape_cli_exposes_all_six_groups(capsys):
    with pytest.raises(SystemExit) as result:
        main(["--help"])
    assert result.value.code == 0
    help_text = capsys.readouterr().out
    for group in ("locators", "vinfastvn", "brochures", "manuals", "warranty", "sales"):
        assert group in help_text
