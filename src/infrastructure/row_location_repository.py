from __future__ import annotations

import gspread
from gspread.utils import absolute_range_name

from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.sheet_repository import column_letter
from src.usecases.locate_rows import ProductColumn


class RowLocationRepository:
    def __init__(self, spreadsheet: gspread.Spreadsheet) -> None:
        self.spreadsheet = spreadsheet

    def read_columns(self) -> list[ProductColumn]:
        sheets = self.spreadsheet.worksheets()
        if not sheets:
            return []
        headers = self.spreadsheet.values_batch_get(
            [absolute_range_name(sheet.title, '1:1') for sheet in sheets],
            params={'valueRenderOption': 'FORMULA'},
        )['valueRanges']
        selected: list[tuple[str, int, str, str]] = []
        for sheet, header in zip(sheets, headers, strict=True):
            values = header.get('values', [])
            codes = ColumnCodes(values)
            for code in (values[0] if values else []):
                if code != 'ASIN_SELL' and not str(code).startswith('LINK_'):
                    continue
                position = codes.index_of(code)
                if position is not None:
                    selected.append((sheet.title, sheet.id, column_letter(position), code))
        if not selected:
            return []
        response = self.spreadsheet.values_batch_get(
            [absolute_range_name(title, f'{letter}4:{letter}') for title, _, letter, _ in selected],
            params={'valueRenderOption': 'FORMULA'},
        )['valueRanges']
        return [
            (*column, [str(row[0]) if row else '' for row in result.get('values', [])])
            for column, result in zip(selected, response, strict=True)
        ]
