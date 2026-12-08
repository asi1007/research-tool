from __future__ import annotations

import argparse
import json
import logging
import os
from pathlib import Path

from rival_research import load_repository
from src.domain.value_objects.asin import Asin
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.logging_config import configure_logging
from src.usecases.group_similar import build_group_order, build_move_requests, split_move_requests
from update_research import LOCK_PATH, acquire_lock

ROOT = Path(__file__).resolve().parent
logger = logging.getLogger("group_similar")
GROUP_NAME_CODE = "OEM_GROUP_NAME"


def scope_for(sheet: str) -> str:
    return "自動調査" if sheet.startswith("自動調査") else sheet


def signature(row: list) -> tuple:
    return tuple((index, str(cell)) for index, cell in enumerate(row)
                 if str(cell).strip() and not str(cell).startswith("="))


def inventory(values: dict[str, list[list]], sheet_ids: dict[str, int]) -> list[dict]:
    records: list[dict] = []
    for sheet, rows in values.items():
        codes = ColumnCodes(rows)
        asin_col, title_col, short_col, rank_col, group_col = [codes.index_of(code) for code in
            ("ASIN_SELL", "TITLE_SELL", "TITLE_BUY", "RIVAL_RANK", GROUP_NAME_CODE)]
        block = ""
        for number, row in enumerate(rows[3:], 4):
            def cell(index: int | None) -> str:
                return str(row[index]) if index is not None and index < len(row) else ""
            asin = Asin.parse(cell(asin_col))
            identifier = f"{sheet_ids[sheet]}:{number}"
            if asin is None or not cell(rank_col) or not block:
                block = identifier
            records.append({"id": identifier, "sheet": sheet, "row": number, "block": block,
                "asin": asin.value if asin else "", "title": cell(title_col), "short": cell(short_col),
                "product_url": f"https://www.amazon.co.jp/dp/{asin.value}" if asin else "",
                "rank": cell(rank_col), "scope": scope_for(sheet),
                "group_name": cell(group_col).strip()})
    return records


def validate_groups(records: list[dict], groups: list[dict]) -> list[list[str]]:
    by_id = {record["id"]: record for record in records}
    block_members: dict[str, set[str]] = {}
    for record in records:
        block_members.setdefault(record["block"], set()).add(record["id"])
    members = []
    for group in groups:
        selected = group["members"]
        if any(member not in by_id for member in selected):
            raise ValueError("グループに不明な行があります。inventoryから作り直してください")
        if len({by_id[member]["scope"] for member in selected}) != 1:
            raise ValueError("業務区分をまたぐ移動はできません")
        for member in selected:
            if not block_members[by_id[member]["block"]].issubset(selected):
                raise ValueError("ライバル行を親から切り離す計画です")
        members.append(selected)
    return members


def write_json(path: Path, data: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as output:
        json.dump(data, output, ensure_ascii=False, indent=2)


def main() -> int:
    parser = argparse.ArgumentParser(description="類似品の判定JSONに従い、データと書式を保持して商品行をまとめる")
    sub = parser.add_subparsers(dest="command", required=True)
    export = sub.add_parser("inventory")
    export.add_argument("--out", type=Path, required=True)
    apply = sub.add_parser("apply")
    apply.add_argument("--inventory", type=Path, required=True)
    apply.add_argument("--groups", type=Path, required=True)
    apply.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    configure_logging(logging.INFO)
    repository = load_repository()
    if args.command == "inventory":
        values = repository.read_all_values()
        sheets = repository.spreadsheet.worksheets()
        ids = {sheet.title: sheet.id for sheet in sheets if sheet.title in values}
        records = inventory(values, ids)
        write_json(args.out, {"spreadsheet_id": repository.spreadsheet.id, "values": values,
            "sheet_ids": ids, "widths": {sheet.title: sheet.col_count for sheet in sheets}, "records": records})
        print(json.dumps({"sheets": len(values), "rows": len(records), "out": str(args.out)}, ensure_ascii=False))
        return 0
    handle = acquire_lock(LOCK_PATH)
    if handle is None:
        raise RuntimeError("調査シートの更新が実行中です。終了後に再実行してください")
    try:
        snapshot = json.loads(args.inventory.read_text())
        if snapshot["spreadsheet_id"] != repository.spreadsheet.id:
            raise ValueError("別のブックのinventoryです")
        groups = json.loads(args.groups.read_text())["groups"]
        members = validate_groups(snapshot["records"], groups)
        original = {sheet: [record["id"] for record in snapshot["records"] if record["sheet"] == sheet]
                    for sheet in snapshot["values"]}
        desired = build_group_order(original, members)
        affected = [sheet for sheet in original if original[sheet] != desired[sheet]]
        current = repository.read_all_values()
        if current != snapshot["values"]:
            raise ValueError("inventory取得後にシートが変わりました。取得と判定をやり直してください")
        if affected:
            cross_sheets = [sheet for sheet in affected if scope_for(sheet) == "自動調査"]
            layouts = [snapshot["values"][sheet][0] for sheet in cross_sheets]
            widths = {snapshot["widths"][sheet] for sheet in cross_sheets}
            if any(layout != layouts[0] for layout in layouts) or len(widths) > 1:
                raise ValueError("移動元と移動先の列配置が異なります")
            requests = build_move_requests(original, desired, snapshot["sheet_ids"], next(iter(widths), 48))
        else:
            requests = []
        report = {"groups": len(groups), "grouped_rows": len(set(x for group in members for x in group)),
            "requests": len(requests), "sheets": affected, "dry_run": args.dry_run}
        print(json.dumps(report, ensure_ascii=False))
        if args.dry_run or not requests:
            return 0
        execution = {"desired": desired, "report": report, "completed_requests": 0}
        journal = args.inventory.with_suffix(".execution.json")
        write_json(journal, execution)
        batches = split_move_requests(requests)
        for number, batch in enumerate(batches, 1):
            repository.apply_requests(batch)
            execution["completed_requests"] += len(batch)
            write_json(journal, execution)
            logger.info("類似品の移動を反映しました", extra={"context": {
                "batch": number, "total_batches": len(batches),
                "completed_requests": execution["completed_requests"],
            }})
        after = repository.read_all_values()
        originals = {record["id"]: snapshot["values"][record["sheet"]][record["row"]-1]
                     for record in snapshot["records"]}
        asin_by_id = {record["id"]: record["asin"] for record in snapshot["records"]}
        for sheet, identifiers in desired.items():
            rows = after[sheet][3:]
            while len(rows) < len(identifiers) and not any(str(cell).strip() for cell in originals[identifiers[len(rows)]]):
                rows.append([])
            if len(rows) != len(identifiers):
                raise RuntimeError(f"移動後の行数不一致: {sheet}")
            for identifier, row in zip(identifiers, rows):
                before = originals[identifier]
                asin_column = ColumnCodes(after[sheet]).index_of("ASIN_SELL")
                if asin_by_id[identifier] and asin_column is not None:
                    parsed = Asin.parse(str(row[asin_column]) if asin_column < len(row) else "")
                    if parsed is None or parsed.value != asin_by_id[identifier]:
                        raise RuntimeError(f"移動後のASIN不一致: {sheet} / {identifier}")
                if signature(before) != signature(row):
                    raise RuntimeError(f"移動後の値不一致: {sheet} / {identifier}")
                if sum(str(cell).startswith("=") for cell in before) != sum(str(cell).startswith("=") for cell in row):
                    raise RuntimeError(f"移動後の数式数不一致: {sheet} / {identifier}")
                if any("#REF!" in str(cell) and "#REF!" not in str(before) for cell in row):
                    raise RuntimeError(f"移動後に参照エラー: {sheet} / {identifier}")
        print(json.dumps({"verified": True, "total_rows": sum(len(rows) for rows in desired.values())}))
        return 0
    finally:
        handle.close()


if __name__ == "__main__":
    raise SystemExit(main())
