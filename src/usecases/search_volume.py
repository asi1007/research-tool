from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

from src.domain.value_objects.asin import Asin
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.sheet_repository import DEFAULT_HEADER_ROW
from src.usecases.fill_keywords import ASIN_CODE, KEYWORD_CODE

VOLUME_CODE = 'NOTE_BUY_OTHER4'


def keyword_lines(value: object) -> list[str]:
    return [word.strip() for word in str(value or '').splitlines() if word.strip()]


def parse_volumes(payload: dict, month: str) -> dict[str, int]:
    if payload.get('code') != 'OK':
        raise ValueError('セラースプライトが取得を拒否しました')
    data = payload.get('data')
    if not isinstance(data, dict) or not isinstance(data.get('items'), list):
        raise ValueError('セラースプライトの検索結果の一覧がありません')
    result: dict[str, int] = {}
    for item in data['items']:
        if item.get('month') != month:
            raise ValueError('検索数の集計月が一致しません')
        if item.get('supplement') == 'Y':
            continue
        count = item.get('searches')
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            result[str(item['keyword'])] = count
    return result


def _pending_rows(values: list[list]) -> Iterator[tuple[int, int, list[str]]]:
    codes = ColumnCodes(values)
    asin_column = codes.index_of(ASIN_CODE)
    keyword_column = codes.index_of(KEYWORD_CODE)
    volume_column = codes.index_of(VOLUME_CODE)
    if None in (asin_column, keyword_column, volume_column):
        return
    rows = values[DEFAULT_HEADER_ROW:]
    asins = [Asin.parse(row[asin_column]) if len(row) > asin_column else None for row in rows]
    counts = Counter(str(asin) for asin in asins if asin is not None)
    for index, (row, asin) in enumerate(zip(rows, asins, strict=True), DEFAULT_HEADER_ROW + 1):
        if asin is None or counts[str(asin)] != 1:
            continue
        if len(row) > volume_column and str(row[volume_column]).strip():
            continue
        if len(row) > keyword_column and (words := keyword_lines(row[keyword_column])):
            yield index, volume_column, words


def pending_keywords(values: list[list]) -> list[str]:
    return list(dict.fromkeys(word for _, _, words in _pending_rows(values) for word in words))


def plan_volume_updates(
    values: list[list], volumes: dict[str, int], queried_keywords: set[str] | None = None
) -> dict[int, dict[int, object]]:
    updates: dict[int, dict[int, object]] = {}
    for index, vi, words in _pending_rows(values):
        if queried_keywords is None or set(words) <= queried_keywords:
            updates[index] = {vi:'\n'.join(str(volumes[word]) if word in volumes else '未取得' for word in words)}
    return updates
