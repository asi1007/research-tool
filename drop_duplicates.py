from __future__ import annotations

import argparse
import logging
import sys
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv

from src.domain.value_objects.asin import Asin
from src.domain.value_objects.discovery_band import discovery_sheets
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.env import require_env
from src.infrastructure.logging_config import configure_logging
from src.infrastructure.sheet_repository import GoogleSheetRepository
from src.usecases.drop_duplicates import DuplicateRow, rows_to_remove

PROJECT_ROOT = Path(__file__).resolve().parent
ASIN_CODE = "ASIN_SELL"
TITLE_CODE = "TITLE_SELL"
HEADER_ROWS = 3
# 自動調査タブ以外にも重複は出る。fetch_products と同じ対象に揃える
FIXED_SHEETS = ("優先", "1000円周辺", "単価1500~", "単価2000~")

logger = logging.getLogger("drop_duplicates")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="同じASINの行が複数あるタブで、調査結果の入っていない重複行を消す"
    )
    parser.add_argument("--sheet", help="対象タブ（省略時は自動調査タブと既定タブすべて）")
    parser.add_argument("--exclude-asin", action="append", default=[], help="判定にかけないASIN")
    parser.add_argument("--dry-run", action="store_true", help="消さずに対象だけ表示する")
    parser.add_argument("--debug", action="store_true", help="DEBUGログを出力する")
    return parser.parse_args(argv)


def duplicate_groups(
    values: list[list], asin_index: int, exclude: set[str]
) -> dict[str, list[DuplicateRow]]:
    title_index = ColumnCodes(values).index_of(TITLE_CODE)
    groups: dict[str, list[DuplicateRow]] = defaultdict(list)
    for offset, row in enumerate(values[HEADER_ROWS:]):
        raw = str(row[asin_index]) if asin_index < len(row) else ""
        asin = Asin.parse(raw)
        if asin is None or asin.value in exclude:
            continue
        groups[asin.value].append(
            DuplicateRow(
                row_number=HEADER_ROWS + offset + 1,
                raw_asin=raw,
                filled_cells=sum(1 for cell in row if str(cell).strip()),
                has_title=bool(
                    title_index is not None
                    and title_index < len(row)
                    and str(row[title_index]).strip()
                ),
            )
        )
    return {asin: rows for asin, rows in groups.items() if len(rows) > 1}


def resolve_sheets(args: argparse.Namespace, sheet_titles: list[str]) -> list[str]:
    if args.sheet:
        return [args.sheet]
    return [*discovery_sheets(sheet_titles), *[s for s in FIXED_SHEETS if s in sheet_titles]]


def run(args: argparse.Namespace, repository: GoogleSheetRepository) -> int:
    exclude = {a.upper() for a in args.exclude_asin}
    removed_total = 0

    for sheet in resolve_sheets(args, repository.sheet_titles()):
        values = repository.read_values(sheet)
        asin_index = ColumnCodes(values).index_of(ASIN_CODE)
        if asin_index is None:
            continue

        groups = duplicate_groups(values, asin_index, exclude)
        row_numbers: list[int] = []
        for asin, rows in sorted(groups.items()):
            remove = rows_to_remove(rows)
            keep = next(r for r in rows if r.row_number not in remove)
            row_numbers.extend(remove)
            print(f"{sheet:<20} {asin}  残す 行{keep.row_number}  消す {remove}")

        if not row_numbers or args.dry_run:
            continue

        # 行番号は削除で動くので、リポジトリ側が下から消す
        removed = repository.delete_rows(sheet, row_numbers)
        removed_total += removed
        logger.info(
            "重複行を消しました",
            extra={"context": {"sheet": sheet, "rows": removed}},
        )

    print(f"\n{'消す予定' if args.dry_run else '消した'} 合計 {removed_total if not args.dry_run else ''}".rstrip())
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(logging.DEBUG if args.debug else logging.INFO)
    load_dotenv(PROJECT_ROOT / ".env")

    repository = GoogleSheetRepository(
        service_account_file=str(PROJECT_ROOT / require_env("SERVICE_ACCOUNT_FILE")),
        spreadsheet_id=require_env("RESEARCH_SPREADSHEET_ID"),
    )
    return run(args, repository)


if __name__ == "__main__":
    sys.exit(main())
