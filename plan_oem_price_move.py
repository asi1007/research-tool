from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from dotenv import load_dotenv

from src.domain.value_objects.asin import Asin
from src.infrastructure.env import require_env
from src.infrastructure.row_location_repository import RowLocationRepository
from src.infrastructure.sheet_repository import GoogleSheetRepository
from src.usecases.locate_rows import locate
from src.usecases.oem_price_routing import route_groups

ROOT = Path(__file__).resolve().parent


def main() -> int:
    parser = argparse.ArgumentParser(description='OEMの商品グループを最小カート価格で振り分ける移動計画（読取専用）')
    parser.add_argument('--from', dest='source', default='優先')
    parser.add_argument('--group', action='append', nargs='+', required=True, metavar='ASIN')
    args = parser.parse_args()
    groups = [[asin.upper() for asin in group] for group in args.group]
    asins = [asin for group in groups for asin in group]
    load_dotenv(ROOT / '.env')
    book_id = require_env('RESEARCH_SPREADSHEET_ID')
    repo = GoogleSheetRepository(str(ROOT / require_env('SERVICE_ACCOUNT_FILE')), book_id)
    book = repo.spreadsheet
    try:
        matches = locate(asins, RowLocationRepository(book).read_columns(), book_id)
        source = book.worksheet(args.source)
        values = source.get(value_render_option='UNFORMATTED_VALUE')
        asin_column = values[0].index('ASIN_SELL')
        price_column = values[0].index('PRICE_SELL')
        prices: dict[str, object] = {}
        for result in matches:
            asin = result['query']
            positions = [match['row'] for match in result['matches'] if match['sheet'] == args.source]
            if len(positions) != 1:
                raise ValueError(f'{args.source}で対象行を1行に特定できません: {asin}')
            row = values[positions[0] - 1]
            parsed = Asin.parse(str(row[asin_column]))
            if not parsed or parsed.value != asin:
                raise ValueError(f'照合中に行が変わりました: {asin}')
            prices[asin] = row[price_column] if price_column < len(row) else None

        routes = route_groups(repo.sheet_titles(), groups, prices)
        locations = {result['query']: result['matches'] for result in matches}
        for route in routes:
            if route.destination == args.source:
                continue
            for asin in route.asins:
                if any(match['sheet'] == route.destination for match in locations[asin]):
                    raise ValueError(f'移動先に同じASINが存在します: {route.destination} {asin}')
    except ValueError as error:
        parser.exit(1, f'{error}\n')

    print(json.dumps({'source': args.source, 'groups': [asdict(route) for route in routes]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
