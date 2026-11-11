from __future__ import annotations

import re
from datetime import date
from urllib.parse import parse_qs, urlparse
from src.domain.value_objects.asin import Asin
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.sheet_repository import last_filled_row


def seller_id_from_url(url: str) -> str:
    parsed = urlparse(url)
    seller = parse_qs(parsed.query).get('me', parse_qs(parsed.query).get('seller', ['']))[0]
    if parsed.hostname not in {'www.amazon.co.jp', 'amazon.co.jp'} or not re.fullmatch(r'A[A-Z0-9]+', seller):
        raise ValueError('Amazon.co.jp のセラーID付きURLを指定してください')
    return seller


def plan_seller_append(values: list[list], products: list[dict], seller: str, surveyed_on: date) -> dict[int, dict[int, object]]:
    codes = ColumnCodes(values)
    indices = {code: codes.index_of(code) for code in ('ASIN_SELL','TITLE_SELL','PRICE_SELL','IMAGE','NOTE_BUY_OTHER2','RIVAL_RANK')}
    if any(indices[code] is None for code in ('ASIN_SELL','NOTE_BUY_OTHER2')):
        raise ValueError('ASIN列または備考列がありません')
    asin_index = indices['ASIN_SELL']
    seen = {str(asin) for row in values[3:] if asin_index < len(row) and (asin := Asin.parse(row[asin_index]))}
    updates: dict[int, dict[int, object]] = {}
    start = max(last_filled_row(values), 3)
    for product in products:
        asin = str(product['asin'])
        if Asin.parse(asin) is None:
            raise ValueError('不正なASIN')
        if asin in seen:
            continue
        seen.add(asin)
        url = f'https://www.amazon.co.jp/dp/{asin}'
        note = f'セラー調査 {surveyed_on.isoformat()} 出品者 {seller}'
        for key, label in [('sales_badge','月間購入表示'),('rating','評価'),('reviews','レビュー数')]:
            if product.get(key):
                note += f" / {label}: {product[key]}"
        fields = {'ASIN_SELL':f'=HYPERLINK("{url}","{asin}")','TITLE_SELL':product.get('title',''),'PRICE_SELL':product.get('price',''),'NOTE_BUY_OTHER2':note,'RIVAL_RANK':f"セラー内表示順 {product.get('rank','')}"}
        if product.get('image'):
            fields['IMAGE'] = f'=HYPERLINK("{url}",IMAGE("{product["image"]}"))'
        updates[start + len(updates) + 1] = {indices[code]: value for code,value in fields.items() if indices[code] is not None and value != ''}
    return updates


def plan_seller_formulas(values: list[list], source: list[list]) -> dict[int, dict[int, object]]:
    from src.infrastructure.sheet_repository import column_letter
    from src.usecases.formula_filler import formula_columns, find_template, rebase_formula

    target_codes = ColumnCodes(values)
    column_map = {column_letter(index): column_letter(target) for index,code in enumerate(source[0]) if code and (target := target_codes.index_of(code)) is not None}
    asin_column = target_codes.index_of('ASIN_SELL')
    if asin_column is None:
        raise ValueError('ASIN列がありません')
    updates: dict[int, dict[int, object]] = {}
    for column in formula_columns(source):
        target = target_codes.index_of(source[0][column])
        template = find_template(source,column,3)
        if target is None or template is None:
            continue
        source_row, formula = template
        for row_number,row in enumerate(values[3:],4):
            if asin_column >= len(row) or Asin.parse(row[asin_column]) is None:
                continue
            if target < len(row) and str(row[target]).strip():
                continue
            rewritten = rebase_formula(formula,source_row,row_number,column_map)
            if rewritten:
                updates.setdefault(row_number,{})[target] = rewritten
    return updates
