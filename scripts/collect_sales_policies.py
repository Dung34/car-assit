"""Compatibility CLI for sales-policy discovery and PDF collection."""

import argparse

from scripts.scape.sales.cli import main as sales_main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("discover", "download"))
    args, options = parser.parse_known_args(argv)
    return sales_main(["collect" if args.action == "download" else "discover", *options])


if __name__ == "__main__":
    raise SystemExit(main())
