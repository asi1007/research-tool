from __future__ import annotations

import argparse
import json
from pathlib import Path

from gspread.utils import absolute_range_name

from group_similar import signature, validate_groups, write_json
from rival_research import load_repository
from src.usecases.bulk_sort_oem import build_bulk_requests, remap_formula, row_height_requests
from src.usecases.group_similar import build_group_order
from update_research import LOCK_PATH, acquire_lock


def main() -> None:
    parser = argparse.ArgumentParser(description='OEMの並べ替え計画をタブごとのネイティブソートで適用し、数式の参照先と行の高さを保持する')
    parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--groups', type=Path, required=True)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    handle = acquire_lock(LOCK_PATH)
    if handle is None:
        raise RuntimeError('調査シートの更新が実行中です')
    try:
        snapshot = json.loads(args.inventory.read_text())
        groups = json.loads(args.groups.read_text())['groups']
        members = validate_groups(snapshot['records'], groups)
        original = {sheet: [r['id'] for r in snapshot['records'] if r['sheet'] == sheet] for sheet in snapshot['values']}
        desired = build_group_order(original, members)
        affected = [sheet for sheet in original if original[sheet] != desired[sheet]]
        plans = {sheet: build_bulk_requests(snapshot['sheet_ids'][sheet], snapshot['widths'][sheet], snapshot['values'][sheet], original[sheet], desired[sheet]) for sheet in affected}
        repository = load_repository()
        if repository.spreadsheet.id != snapshot['spreadsheet_id'] or repository.read_all_values() != snapshot['values']:
            raise ValueError('現在のシートがinventoryと一致しません')
        print(json.dumps({'affected': affected, 'requests': sum(map(len, plans.values())), 'dry_run': args.dry_run}, ensure_ascii=False), flush=True)
        if args.dry_run:
            return
        ranges = [absolute_range_name(sheet, f'A4:A{3+len(original[sheet])}') for sheet in affected]
        response = repository.spreadsheet.fetch_sheet_metadata(params={'includeGridData': True, 'ranges': ranges,
            'fields': 'sheets(properties(sheetId),data(startRow,rowMetadata(pixelSize,hiddenByUser)))'})
        heights = {sheet['properties']['sheetId']: sheet.get('data', [{}])[0].get('rowMetadata', []) for sheet in response['sheets']}
        for sheet in affected:
            sid = snapshot['sheet_ids'][sheet]
            height_updates = row_height_requests(sid, heights[sid], original[sheet], desired[sheet])
            plans[sheet][-1:-1] = height_updates
        execution = {'desired': desired, 'affected': affected, 'completed_sheets': [], 'heights': heights, 'inflight_sheet': None}
        journal = args.inventory.with_suffix('.bulk-execution.json')
        write_json(journal, execution)
        for sheet in affected:
            execution['inflight_sheet'] = sheet
            write_json(journal, execution)
            repository.apply_requests(plans[sheet])
            execution['completed_sheets'].append(sheet)
            execution['inflight_sheet'] = None
            write_json(journal, execution)
            print(json.dumps({'completed_sheet': sheet, 'completed': len(execution['completed_sheets']), 'total': len(affected)}, ensure_ascii=False), flush=True)
        after = repository.read_all_values()
        originals = {r['id']: snapshot['values'][r['sheet']][r['row']-1] for r in snapshot['records']}
        for sheet, ids in desired.items():
            positions = {member: number for number, member in enumerate(ids, 4)}
            row_map = {number: positions[member] for number, member in enumerate(original[sheet], 4)}
            actual = after[sheet][3:]
            actual += [[] for _ in range(max(0, len(ids)-len(actual)))]
            if len(actual) != len(ids):
                raise RuntimeError(f'行数が一致しません: {sheet}')
            for member, row in zip(ids, actual):
                before = originals[member]
                if signature(before) != signature(row):
                    raise RuntimeError(f'商品データが一致しません: {sheet}/{member}')
                width = max(len(before), len(row))
                for column in range(width):
                    old = before[column] if column < len(before) else ''
                    new = row[column] if column < len(row) else ''
                    if isinstance(old, str) and old.startswith('='):
                        expected = remap_formula(old, row_map) if sheet in affected else old
                        if new != expected:
                            raise RuntimeError(f'数式参照が一致しません: {sheet}/{member}/{column}')
                    elif isinstance(new, str) and new.startswith('='):
                        raise RuntimeError(f'数式が増えています: {sheet}/{member}/{column}')
        execution['verified'] = True
        write_json(journal, execution)
        print(json.dumps({'verified': True, 'total_rows': sum(map(len, desired.values()))}), flush=True)
    finally:
        handle.close()


if __name__ == '__main__':
    main()
