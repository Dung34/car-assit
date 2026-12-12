"""Compatibility CLI for manual discovery and PDF collection."""

import argparse
import sys

from scripts.scape.manuals.cli import main as manuals_main


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("discover", "download"))
    args, options = parser.parse_known_args(argv)
    command = ["discover"] if args.action == "discover" else ["collect", "--kind", "pdf"]
    return manuals_main([*command, *options])


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
