from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from playwright.async_api import async_playwright

from fill_keywords import build_repository
from src.domain.value_objects.research_sheets import candidate_sheets
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.logging_config import configure_logging
from src.infrastructure.sellersprite_volume_client import SellerSpriteVolumeClient
from src.infrastructure.sellersprite_login import DEFAULT_CREDENTIALS, MINER_URL, login, validate_session
from src.infrastructure.sheet_repository import column_letter
from src.usecases.search_volume import pending_keywords, plan_volume_updates

logger = logging.getLogger('fill_search_volume')


def previous_month() -> str:
    return (date.today().replace(day=1) - timedelta(days=1)).strftime('%Y.%m')


def validate_month(value: str) -> str:
    try:
        parsed = datetime.strptime(value, '%Y.%m')
    except ValueError:
        raise argparse.ArgumentTypeError('対象月はYYYY.MMで指定してください') from None
    if parsed.strftime('%Y.%m') != value:
        raise argparse.ArgumentTypeError('対象月はYYYY.MMで指定してください')
    return value


def arguments(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='日本Amazonの月間検索数をセラースプライトから補完する')
    parser.add_argument('--session', type=Path, help='一時セッションJSON。省略時は保存済み認証情報でログイン')
    parser.add_argument('--credentials', type=Path, default=DEFAULT_CREDENTIALS)
    parser.add_argument('--month', type=validate_month, default=previous_month(), help='YYYY.MM（既定: 前月）')
    parser.add_argument('--sheet', action='append')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--cache', type=Path, default=Path('data/search_volume_cache.json'))
    return parser.parse_args(argv)


async def run(args: argparse.Namespace) -> None:
    load_dotenv(Path(__file__).parent / '.env')
    repository = build_repository()
    values = repository.read_all_values()
    sheets = args.sheet or candidate_sheets(list(values))
    keywords = list(dict.fromkeys(word for sheet in sheets for word in pending_keywords(values[sheet])))
    cache_key = f'JP:{args.month}'
    cache = json.loads(args.cache.read_text()) if args.cache.exists() else {}
    saved = cache.setdefault(cache_key, {'volumes':{}, 'queried':[]})
    pending = [word for word in keywords if word not in set(saved['queried'])]
    logger.info('検索数の対象', extra={'context':{'keywords':len(keywords),'pending':len(pending),'sheets':len(sheets)}})
    if args.dry_run:
        return
    if not keywords:
        return
    if pending:
        await fetch_pending(args, pending, saved, cache)
    for sheet in sheets:
        latest = repository.read_values(sheet)
        updates = plan_volume_updates(latest, saved['volumes'], queried_keywords=set(saved['queried']))
        if not updates:
            continue
        repository.apply_updates(sheet,updates)
        worksheet = repository.spreadsheet.worksheet(sheet)
        column = ColumnCodes(latest).index_of('NOTE_BUY_OTHER4')
        note = f'取得元: SellerSprite\n市場: Amazon.co.jp\n対象月: {args.month}\n取得日: {date.today()}\n検索ワード欄と同じ順。未取得は完全一致語の検索数を取得できなかったもの。'
        old_notes = worksheet.get_notes()
        notes: dict[str, str] = {}
        for row in updates:
            existing = old_notes[row - 1][column] if len(old_notes) >= row and len(old_notes[row - 1]) > column else ''
            notes[f'{column_letter(column)}{row}'] = f'{existing}\n{note}'.strip()
        worksheet.update_notes(notes)
        actual = repository.read_values(sheet)
        for row,cells in updates.items():
            if any(str(actual[row-1][col]) != str(value) for col,value in cells.items()):
                raise RuntimeError(f'書込後の行が変わっています: {sheet}:{row}')
        logger.info('検索数書込検証済み',extra={'context':{'sheet':sheet,'rows':len(updates),'missing_words':sum(str(value).splitlines().count('未取得') for cells in updates.values() for value in cells.values())}})


async def fetch_pending(args: argparse.Namespace, pending: list[str], saved: dict, cache: dict) -> None:
    if args.session is not None:
        validate_session(args.session)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context(storage_state=str(args.session) if args.session else None)
            page = await context.new_page()
            if args.session is None:
                await login(page, args.credentials)
            await page.goto(MINER_URL, wait_until='domcontentloaded')
            client = SellerSpriteVolumeClient(page, args.month)
            for start in range(0, len(pending), 200):
                batch = pending[start:start + 200]
                found = await client.fetch(batch)
                saved['volumes'].update(found)
                saved['queried'].extend(batch)
                args.cache.parent.mkdir(parents=True, exist_ok=True)
                args.cache.write_text(json.dumps(cache, ensure_ascii=False))
                logger.info('検索数取得', extra={'context': {'processed': min(start + 200, len(pending)), 'total': len(pending), 'found': len(found)}})
                if start + 200 < len(pending):
                    await asyncio.sleep(2)
        finally:
            await browser.close()


def main() -> int:
    configure_logging(logging.INFO)
    args = arguments()
    try:
        asyncio.run(run(args))
    except Exception:
        logger.exception('検索数の自動補完に失敗しました')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
