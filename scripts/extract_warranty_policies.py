"""Compatibility CLI: collect original warranty PDFs; Markdown extraction is retired."""

import argparse
from pathlib import Path

from scripts.scape.warranty.cli import main as warranty_main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="Accepted for compatibility; PDFs are collected"
    )
    parser.add_argument("--raw-dir", type=Path)
    args, options = parser.parse_known_args(argv)
    if args.raw_dir:
        if args.raw_dir.name != "raw":
            parser.error("Use --data-dir DATA_DIR with the new warranty collector")
        options = ["--data-dir", str(args.raw_dir.parent), *options]
    return warranty_main(["collect", *options])


if __name__ == "__main__":
    raise SystemExit(main())
