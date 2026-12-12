"""Compatibility CLI for HTML manual collection into Markdown."""

import sys

from scripts.scape.manuals.cli import main as manuals_main


def main(argv: list[str] | None = None) -> int:
    return manuals_main(["collect", "--kind", "html", *(sys.argv[1:] if argv is None else argv)])


if __name__ == "__main__":
    raise SystemExit(main())
