from __future__ import annotations

import re
from collections import defaultdict
from typing import Protocol
from urllib.parse import urlsplit

from src.domain.value_objects.asin import Asin
from src.domain.value_objects.offer_id import OfferId

ProductColumn = tuple[str, int, str, str, list[str]]
ProductKey = tuple[str, str]


class LocationRepository(Protocol):
    def read_columns(self) -> list[ProductColumn]: ...


def product_key(raw: str) -> ProductKey:
    text = raw.strip()
    hyperlink = re.match(r'^=HYPERLINK\(\s*"([^"]+)"', text, re.IGNORECASE)
    if hyperlink:
        text = hyperlink.group(1)
    if text.lower().startswith(('https://', 'http://')):
        host = (urlsplit(text).hostname or '').lower()
        if host == '1688.com' or host.endswith('.1688.com'):
            offer = OfferId.parse(text)
            if offer:
                return 'offer', offer.value
        elif host == 'amazon.co.jp' or host.endswith('.amazon.co.jp'):
            asin = Asin.parse(text)
            if asin:
                return 'asin', asin.value
    else:
        asin = Asin.parse(text)
        if asin:
            return 'asin', asin.value
        offer = OfferId.parse(text)
        if offer:
            return 'offer', offer.value
    raise ValueError('ASIN・Amazon.co.jpの商品URL・1688の商品URLを指定してください')


def locate(queries: list[str], columns: list[ProductColumn], spreadsheet_id: str) -> list[dict]:
    keys = [product_key(query) for query in queries]
    wanted = set(keys)
    index: dict[ProductKey, list[dict]] = defaultdict(list)
    for title, gid, letter, code, cells in columns:
        for row, value in enumerate(cells, start=4):
            try:
                key = product_key(value)
            except ValueError:
                continue
            if key in wanted:
                index[key].append({
                    'sheet': title, 'sheet_id': gid, 'row': row,
                    'cell': f'{letter}{row}', 'column_code': code,
                    'cell_url': f'https://docs.google.com/spreadsheets/d/{spreadsheet_id}/edit?gid={gid}&range={letter}{row}',
                })
    return [
        {
            'query': query,
            'product_url': Asin(key[1]).amazon_url if key[0] == 'asin' else OfferId(key[1]).detail_url,
            'matches': index[key],
        }
        for query, key in zip(queries, keys)
    ]
