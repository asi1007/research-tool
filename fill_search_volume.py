from __future__ import annotations

import argparse
import asyncio
import getpass
import json
import logging
import sys
import warnings
from datetime import date, datetime, timedelta
from pathlib import Path

from dotenv import load_dotenv
from playwright.async_api import async_playwright

from fill_keywords import build_repository
from src.domain.value_objects.research_sheets import candidate_sheets
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.logging_config import configure_logging
from src.infrastructure.sellersprite_volume_client import SellerSpriteVolumeClient
from src.infrastructure.sellersprite_chrome import authenticate
from src.infrastructure.sellersprite_login import (
    DEFAULT_CREDENTIALS, MINER_URL, LoginFailed, update_password, validate_session,
)
from src.infrastructure.sheet_repository import column_letter
from src.usecases.fill_keywords import ASIN_CODE, KEYWORD_CODE
from src.usecases.search_volume import VOLUME_CODE, pending_keywords, plan_volume_updates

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
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--session', type=Path, help='一時セッションJSON。省略時は保存済み認証情報でログイン')
    mode.add_argument('--set-password', action='store_true', help='端末で非表示入力し、ログイン成功後に保存して終了')
    parser.add_argument('--credentials', type=Path, default=DEFAULT_CREDENTIALS)
    parser.add_argument('--month', type=validate_month, default=previous_month(), help='YYYY.MM（既定: 前月）')
    parser.add_argument('--sheet', action='append')
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--cache', type=Path, default=Path('data/search_volume_cache.json'))
    args = parser.parse_args(argv)
    if args.set_password and (args.dry_run or args.sheet):
        parser.error('--set-password は検索数の補完オプションと同時に実行できません')
    return args


async def set_password(path: Path) -> None:
    if not sys.stdin.isatty():
        raise RuntimeError('パスワード更新はターミナルから実行してください')
    with warnings.catch_warnings():
        warnings.simplefilter('error', getpass.GetPassWarning)
        password = getpass.getpass('セラースプライトのパスワード（非表示）: ')
        if not password or password != getpass.getpass('確認のためもう一度（非表示）: '):
            raise ValueError('入力が空または一致しません。ログインせずに終了します')
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            await update_password(await browser.new_page(), path, password)
        finally:
            await browser.close()
    logger.info('セラースプライトのログインを確認し、保存情報を更新しました')


async def run(args: argparse.Namespace) -> None:
    if args.set_password:
        await set_password(args.credentials)
        return
    load_dotenv(Path(__file__).parent / '.env')
    repository = build_repository()
    values = repository.read_all_values()
    sheets = args.sheet or candidate_sheets(list(values))
    targets = {sheet: words for sheet in sheets if (words := pending_keywords(values[sheet]))}
    keywords = list(dict.fromkeys(word for words in targets.values() for word in words))
    cache_key = f'JP:{args.month}'
    cache = json.loads(args.cache.read_text()) if args.cache.exists() else {}
    saved = cache.setdefault(cache_key, {'volumes':{}, 'queried':[]})
    queried = set(saved['queried'])
    pending = [word for word in keywords if word not in queried]
    logger.info('検索数の対象', extra={'context':{'keywords':len(keywords),'pending':len(pending),'sheets':len(sheets)}})
    if args.dry_run:
        return
    if not keywords:
        return
    rejection = None
    if pending:
        try:
            await fetch_pending(args, pending, saved, cache)
        except LoginFailed as exc:
            # 照会済みの語だけで完結する行を先に反映し、未照会の語を未収録扱いしない。
            rejection = exc
    for sheet in targets:
        latest = repository.read_values(sheet)
        updates = plan_volume_updates(latest, saved['volumes'], queried_keywords=set(saved['queried']))
        if not updates:
            continue
        worksheet = repository.spreadsheet.worksheet(sheet)
        column = ColumnCodes(latest).index_of(VOLUME_CODE)
        if column is None:
            raise RuntimeError(f'検索数列がありません: {sheet}')
        note = f'取得元: SellerSprite\n市場: Amazon.co.jp\n対象月: {args.month}\n取得日: {date.today()}\n検索ワード欄と同じ順。未取得は完全一致語の検索数を取得できなかったもの。'
        old_notes = worksheet.get_notes()
        notes: dict[str, str] = {}
        for row in updates:
            existing = old_notes[row - 1][column] if len(old_notes) >= row and len(old_notes[row - 1]) > column else ''
            notes[f'{column_letter(column)}{row}'] = f'{existing}\n{note}'.strip()
        repository.apply_updates(sheet, updates)
        worksheet.update_notes(notes)
        verify_updates(sheet, latest, repository.read_values(sheet), updates, notes, worksheet.get_notes())
        logger.info('検索数書込検証済み',extra={'context':{'sheet':sheet,'rows':len(updates),'missing_words':sum(str(value).splitlines().count('未取得') for cells in updates.values() for value in cells.values())}})
    if rejection is not None:
        raise rejection


def verify_updates(
    sheet: str, before: list[list], after: list[list], updates: dict[int, dict[int, object]],
    notes: dict[str, str], actual_notes: list[list[str]],
) -> None:
    codes = ColumnCodes(before)
    columns = [codes.index_of(code) for code in (ASIN_CODE, KEYWORD_CODE)]
    for row, cells in updates.items():
        if row > len(after) or row > len(actual_notes):
            raise RuntimeError(f'検索数の書込検証で対象行が見つかりません: {sheet}:{row}')
        actual = after[row - 1]
        if any(index is None or index >= len(actual) or before[row-1][index] != actual[index] for index in columns):
            raise RuntimeError(f'検索数の書込検証で商品または検索語が変わっています: {sheet}:{row}')
        for column, expected in cells.items():
            address = f'{column_letter(column)}{row}'
            row_notes = actual_notes[row - 1]
            if (column >= len(actual) or str(actual[column]) != str(expected)
                    or column >= len(row_notes) or row_notes[column] != notes[address]):
                raise RuntimeError(f'検索数またはノートの書込検証に失敗しました: {sheet}:{address}')


async def fetch_pending(args: argparse.Namespace, pending: list[str], saved: dict, cache: dict) -> None:
    if args.session is not None:
        validate_session(args.session)
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)
        try:
            context = await browser.new_context(storage_state=str(args.session) if args.session else None)
            page = await context.new_page()
            if args.session is None:
                await authenticate(page, args.credentials)
            await page.goto(MINER_URL, wait_until='domcontentloaded')
            client = SellerSpriteVolumeClient(page, args.month)
            can_reauthenticate = args.session is None
            for start in range(0, len(pending), 200):
                batch = pending[start:start + 200]
                try:
                    found = await client.fetch(batch)
                except LoginFailed:
                    if not can_reauthenticate:
                        raise
                    can_reauthenticate = False
                    await context.clear_cookies()
                    await authenticate(page, args.credentials)
                    await page.goto(MINER_URL, wait_until='domcontentloaded')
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
    except Exception as exc:
        if args.set_password:
            logger.error('セラースプライトの認証情報を更新できませんでした（%s）', type(exc).__name__)
            return 1
        logger.exception('検索数の自動補完に失敗しました')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
