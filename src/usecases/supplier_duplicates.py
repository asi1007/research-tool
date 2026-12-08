from __future__ import annotations

from collections import defaultdict

from src.domain.value_objects.asin import Asin
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.sheet_repository import DEFAULT_HEADER_ROW
from src.usecases.build_supplier_updates import SLOTS


def supplierless_duplicate_rows(values: list[list], targets: set[str]) -> list[int]:
    codes = ColumnCodes(values)
    asin_column = codes.index_of('ASIN_SELL')
    supplier_columns = [codes.index_of(slot.link) for slot in SLOTS]
    if asin_column is None or any(column is None for column in supplier_columns):
        return []
    groups: dict[str, list[tuple[int, bool]]] = defaultdict(list)
    for row_number, row in enumerate(values[DEFAULT_HEADER_ROW:],start=DEFAULT_HEADER_ROW + 1):
        asin = Asin.parse(row[asin_column]) if len(row)>asin_column else None
        if asin is None or str(asin) not in targets:
            continue
        has_supplier = any(len(row)>column and bool(str(row[column]).strip()) for column in supplier_columns)
        groups[str(asin)].append((row_number,has_supplier))
    return sorted(row_number for group in groups.values() if len(group)>1 and any(has_supplier for _,has_supplier in group) for row_number,has_supplier in group if not has_supplier)


def retained_row_facts(values: list[list]) -> list[list]:
    result: list[list] = []
    for row in values:
        normalized = ['<formula>' if isinstance(cell,str) and cell.startswith('=') else cell for cell in row]
        while normalized and not str(normalized[-1]).strip():
            normalized.pop()
        result.append(normalized)
    while result and not result[-1]:
        result.pop()
    return result


def supplier_keys(row: list, columns: list[int]) -> frozenset[str]:
    from urllib.parse import urlsplit, urlunsplit
    from src.domain.value_objects.offer_id import OfferId

    keys: set[str] = set()
    for column in columns:
        raw = str(row[column]).strip() if len(row)>column else ''
        if not raw:
            continue
        offer = OfferId.parse(raw)
        if offer:
            keys.add(f'1688:{offer}')
        else:
            parts = urlsplit(raw)
            keys.add(urlunsplit((parts.scheme.lower(),parts.netloc.lower(),parts.path.rstrip('/'),'','')) if parts.netloc else raw)
    return frozenset(keys)


def same_supplier_duplicate_rows(values: list[list], targets: set[str]) -> list[int]:
    from src.usecases.drop_duplicates import DuplicateRow, rows_to_remove

    codes = ColumnCodes(values)
    ai = codes.index_of('ASIN_SELL')
    ti = codes.index_of('TITLE_SELL')
    supplier_columns = [codes.index_of(slot.link) for slot in SLOTS]
    if ai is None or any(column is None for column in supplier_columns):
        return []
    groups: dict[tuple[str,frozenset[str]],list[DuplicateRow]] = defaultdict(list)
    for row_number,row in enumerate(values[DEFAULT_HEADER_ROW:],DEFAULT_HEADER_ROW + 1):
        asin = Asin.parse(row[ai]) if len(row)>ai else None
        if asin is None or str(asin) not in targets:
            continue
        suppliers = supplier_keys(row,supplier_columns)
        if suppliers:
            groups[(str(asin),suppliers)].append(DuplicateRow(row_number,str(row[ai]),sum(bool(str(cell).strip()) for cell in row),ti is not None and len(row)>ti and bool(str(row[ti]).strip())))
    removed: list[int] = []
    for (asin,suppliers),group in groups.items():
        if any(other_asin == asin and suppliers < other_suppliers for other_asin,other_suppliers in groups):
            removed.extend(row.row_number for row in group)
        else:
            removed.extend(rows_to_remove(group))
    return sorted(removed)
