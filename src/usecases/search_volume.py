from __future__ import annotations

from collections import Counter

from src.domain.value_objects.asin import Asin
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.sheet_repository import DEFAULT_HEADER_ROW


def keyword_lines(value: object) -> list[str]:
    return [word.strip() for word in str(value or '').splitlines() if word.strip()]


def parse_volumes(payload: dict, month: str) -> dict[str, int]:
    if payload.get('code') != 'OK':
        raise ValueError('セラースプライトが取得を拒否しました')
    result: dict[str, int] = {}
    for item in (payload.get('data') or {}).get('items') or []:
        if item.get('month') != month:
            raise ValueError('検索数の集計月が一致しません')
        if item.get('supplement') == 'Y':
            continue
        count = item.get('searches')
        if isinstance(count, int) and not isinstance(count, bool) and count >= 0:
            result[str(item['keyword'])] = count
    return result


def pending_keywords(values: list[list]) -> list[str]:
    codes = ColumnCodes(values)
    asin_column = codes.index_of('ASIN_SELL')
    keyword_column = codes.index_of('NOTE_BUY_OTHER3')
    volume_column = codes.index_of('NOTE_BUY_OTHER4')
    if None in (asin_column, keyword_column, volume_column):
        return []
    words: dict[str, None] = {}
    for row in values[DEFAULT_HEADER_ROW:]:
        if len(row) <= asin_column or Asin.parse(row[asin_column]) is None:
            continue
        if len(row) > volume_column and str(row[volume_column]).strip():
            continue
        if len(row) > keyword_column:
            words.update(dict.fromkeys(keyword_lines(row[keyword_column])))
    return list(words)


def plan_volume_updates(
    values: list[list], volumes: dict[str, int], queried_keywords: set[str] | None = None
) -> dict[int, dict[int, object]]:
    codes = ColumnCodes(values)
    ai = codes.index_of('ASIN_SELL')
    ki = codes.index_of('NOTE_BUY_OTHER3')
    vi = codes.index_of('NOTE_BUY_OTHER4')
    if None in (ai, ki, vi):
        return {}
    counts = Counter(str(asin) for row in values[DEFAULT_HEADER_ROW:] if len(row) > ai and (asin := Asin.parse(row[ai])))
    updates: dict[int, dict[int, object]] = {}
    for index, row in enumerate(values[DEFAULT_HEADER_ROW:], start=DEFAULT_HEADER_ROW + 1):
        asin = Asin.parse(row[ai]) if len(row) > ai else None
        if asin is None or counts[str(asin)] != 1 or len(row) <= ki:
            continue
        if len(row) > vi and str(row[vi]).strip():
            continue
        words = keyword_lines(row[ki])
        if words and (queried_keywords is None or set(words) <= queried_keywords):
            updates[index] = {vi:'\n'.join(str(volumes[word]) if word in volumes else '未取得' for word in words)}
    return updates
