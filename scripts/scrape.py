"""CLI chung: python -m scripts.scrape GROUP [options]."""

import argparse

from scripts.scape import brochures, locators, vinfastvn
from scripts.scape.manuals import cli as manuals
from scripts.scape.sales import cli as sales
from scripts.scape.warranty import cli as warranty


def main(argv: list[str] | None = None) -> int:
    scrapers = {
        "locators": locators.main,
        "vinfastvn": vinfastvn.main,
        "brochures": brochures.main,
        "manuals": manuals.main,
        "warranty": warranty.main,
        "sales": sales.main,
    }
    parser = argparse.ArgumentParser(
        description="Thu thập: locators, vinfastvn, brochures, manuals, warranty, sales.",
        epilog="Xem tùy chọn từng nhóm: python -m scripts.scrape GROUP --help",
    )
    parser.add_argument("group", choices=scrapers, help="Nhóm dữ liệu cần thu thập")
    parser.add_argument("args", nargs=argparse.REMAINDER, help="Tùy chọn của scraper tương ứng")
    args = parser.parse_args(argv)
    return scrapers[args.group](args.args)


if __name__ == "__main__":
    raise SystemExit(main())
