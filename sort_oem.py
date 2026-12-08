from __future__ import annotations

import argparse
import json
from pathlib import Path

from group_similar import validate_groups, write_json
from rival_research import load_repository
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.column_mapper import ColumnMapper
from src.infrastructure.logging_config import configure_logging
from src.usecases.sort_oem import numeric_measurement, order_groups
import logging


def prepare(snapshot: dict, groups: list[dict], evaluated: dict[str, list[list]]) -> dict:
    validate_groups(snapshot['records'], groups)
    records = {record['id']: record for record in snapshot['records']}
    by_sheet: dict[str, list[dict]] = {}
    metrics: dict[str, tuple] = {}
    for group in groups:
        sheets = {records[member]['sheet'] for member in group['members']}
        if len(sheets) != 1:
            raise ValueError('先にgroup-similarで類似商品を同じタブに集約してください')
        sheet = next(iter(sheets))
        rows = evaluated[sheet]
        cost_column = ColumnCodes(rows).index_of('COST')
        headers = [str(rows[2][i] if len(rows) > 2 and i < len(rows[2]) and rows[2][i] else
                       rows[1][i] if len(rows) > 1 and i < len(rows[1]) else '')
                   for i in range(max(len(row) for row in rows[:3]))]
        mapper = ColumnMapper(headers)
        sales_column = mapper.column_index('monthly_sold')
        if sales_column is None:
            sales_column = mapper.column_index('quantity')
        if cost_column is None or sales_column is None:
            raise ValueError(f'原価または販売数/FBA数の列がありません: {sheet}')
        for member in group['members']:
            row = rows[records[member]['row'] - 1]
            values = [row[index] if index < len(row) else None for index in (cost_column, sales_column)]
            metrics[member] = tuple(numeric_measurement(value) for value in values)
        by_sheet.setdefault(sheet, []).append(group)
    planned = []
    for sheet, selected in by_sheet.items():
        ordered = order_groups(selected, metrics)
        selected_ids = set(ordered)
        remaining = iter(ordered)
        members = [next(remaining) if record['id'] in selected_ids else record['id']
                   for record in snapshot['records'] if record['sheet'] == sheet]
        planned.append({'name': sheet, 'members': members})
    return {'groups': planned}


def main() -> None:
    parser = argparse.ArgumentParser(description='類似グループを最小原価の昇順、内部を販売数量の降順に計画する')
    parser.add_argument('--inventory', type=Path, required=True)
    parser.add_argument('--groups', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    configure_logging(logging.INFO)
    snapshot = json.loads(args.inventory.read_text())
    groups = json.loads(args.groups.read_text())['groups']
    repository = load_repository()
    if repository.spreadsheet.id != snapshot['spreadsheet_id'] or repository.read_all_values() != snapshot['values']:
        raise ValueError('inventoryが現在のブックと一致しません')
    sheets = list(dict.fromkeys(record['sheet'] for record in snapshot['records']))
    from gspread.utils import absolute_range_name
    response = repository.spreadsheet.values_batch_get([absolute_range_name(sheet) for sheet in sheets], params={'valueRenderOption': 'UNFORMATTED_VALUE'})
    evaluated = {sheet: result.get('values', []) for sheet, result in zip(sheets, response['valueRanges'])}
    result = prepare(snapshot, groups, evaluated)
    if repository.read_all_values() != snapshot['values']:
        raise ValueError('読取中に行が変わりました。inventoryからやり直してください')
    write_json(args.out, result)
    print(json.dumps({'groups': len(groups), 'sheets': list(group['name'] for group in result['groups']), 'out': str(args.out)}, ensure_ascii=False))


if __name__ == '__main__':
    main()
