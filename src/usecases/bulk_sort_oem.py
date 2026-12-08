from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable

STRINGS = re.compile(r'("(?:[^\"]|\"\")*")')
CELL = re.compile(r'(?<![A-Za-z0-9_])(?P<column>\$?[A-Z]{1,3})(?P<absolute>\$?)(?P<row>[1-9][0-9]*)(?![A-Za-z0-9_(])')


def transform_formula(formula: str, transform: Callable[[re.Match], str]) -> str:
    parts = STRINGS.split(formula)
    for index in range(0, len(parts), 2):
        unquoted = parts[index].replace('#REF!', '')
        if ':' in unquoted or '!' in unquoted:
            raise ValueError('一括ソートでは範囲参照・別シート参照を含む数式を自動変換できません')
        parts[index] = CELL.sub(transform, parts[index])
    return ''.join(parts)


def remap_formula(formula: str, row_map: dict[int, int]) -> str:
    return transform_formula(formula, lambda m: f"{m['column']}{m['absolute']}{row_map.get(int(m['row']), int(m['row']))}")


def copied_formula(formula: str, delta: int) -> str:
    return transform_formula(formula, lambda m: f"{m['column']}{m['absolute']}{int(m['row']) if m['absolute'] else int(m['row']) + delta}")


def build_bulk_requests(sheet_id: int, width: int, rows: list[list], original: list[str], desired: list[str]) -> list[dict]:
    if Counter(original) != Counter(desired) or len(set(original)) != len(original):
        raise ValueError('行の集合が一致しません')
    if original == desired:
        return []
    positions = {member: number for number, member in enumerate(desired, 4)}
    row_map = {number: positions[member] for number, member in enumerate(original, 4)}
    patches = []
    for source_row, cells in enumerate(rows, 1):
        target_row = row_map.get(source_row, source_row)
        for column, value in enumerate(cells):
            if not isinstance(value, str) or not value.startswith('='):
                continue
            expected = remap_formula(value, row_map)
            native = copied_formula(value, target_row - source_row)
            if expected != native:
                patches.append({'updateCells': {'start': {'sheetId': sheet_id, 'rowIndex': target_row - 1, 'columnIndex': column},
                    'rows': [{'values': [{'userEnteredValue': {'formulaValue': expected}}]}], 'fields': 'userEnteredValue'}})
    helper = {'sheetId': sheet_id, 'dimension': 'COLUMNS', 'startIndex': width, 'endIndex': width + 1}
    return [
        {'insertDimension': {'range': helper, 'inheritFromBefore': True}},
        {'updateCells': {'start': {'sheetId': sheet_id, 'rowIndex': 3, 'columnIndex': width},
            'rows': [{'values': [{'userEnteredValue': {'numberValue': positions[member]}}]} for member in original], 'fields': 'userEnteredValue'}},
        {'sortRange': {'range': {'sheetId': sheet_id, 'startRowIndex': 3, 'endRowIndex': 3 + len(original), 'startColumnIndex': 0, 'endColumnIndex': width + 1},
            'sortSpecs': [{'dimensionIndex': width, 'sortOrder': 'ASCENDING'}]}},
        *patches,
        {'deleteDimension': {'range': helper}},
    ]


def row_height_requests(sheet_id: int, metadata: list[dict], original: list[str], desired: list[str]) -> list[dict]:
    if len(metadata) < len(original) or any('pixelSize' not in m for m in metadata[:len(original)]):
        raise ValueError('行の高さを完全に取得できませんでした')
    by_id = {member: {'pixelSize': value['pixelSize'], 'hiddenByUser': value.get('hiddenByUser', False)}
             for member, value in zip(original, metadata)}
    runs: list[tuple[int, int, dict]] = []
    for row_index, member in enumerate(desired, 3):
        value = by_id[member]
        if runs and runs[-1][2] == value:
            start, _, properties = runs[-1]
            runs[-1] = (start, row_index + 1, properties)
        else:
            runs.append((row_index, row_index + 1, value))
    return [{'updateDimensionProperties': {
        'range': {'sheetId': sheet_id, 'dimension': 'ROWS', 'startIndex': start, 'endIndex': end},
        'properties': value, 'fields': 'pixelSize,hiddenByUser'}} for start, end, value in runs]
