from __future__ import annotations

import argparse
import asyncio
import json
import logging
from datetime import date
from pathlib import Path
from dotenv import load_dotenv
from src.infrastructure.env import require_env
from src.infrastructure.logging_config import configure_logging
from src.infrastructure.seller_scraper import collect_seller
from src.infrastructure.sheet_repository import GoogleSheetRepository
from src.usecases.seller_research import plan_seller_append, plan_seller_formulas


def main() -> int:
    parser = argparse.ArgumentParser(description='セラーの全ページを調査しOEMシート末尾へ登録')
    sub = parser.add_subparsers(dest='command',required=True)
    collect = sub.add_parser('collect')
    collect.add_argument('url')
    collect.add_argument('--output',type=Path,required=True)
    write = sub.add_parser('write')
    write.add_argument('input',type=Path)
    write.add_argument('--sheet')
    write.add_argument('--dry-run',action='store_true')
    formulas = sub.add_parser('formulas')
    formulas.add_argument('--sheet',required=True)
    formulas.add_argument('--dry-run',action='store_true')
    args = parser.parse_args()
    configure_logging(logging.INFO)
    if args.command == 'collect':
        report = asyncio.run(collect_seller(args.url))
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2))
        print(json.dumps({'products':len(report['products']),'pages':len(report['pages']),'output':str(args.output)}))
        return 0
    load_dotenv(Path(__file__).parent / '.env')
    repository = GoogleSheetRepository(require_env('SERVICE_ACCOUNT_FILE'),require_env('RESEARCH_SPREADSHEET_ID'))
    if args.command == 'formulas':
        source = repository.read_values('優先')
        values = repository.read_values(args.sheet)
        updates = plan_seller_formulas(values,source)
        if not args.dry_run:
            repository.apply_updates(args.sheet,updates)
        print(json.dumps({'sheet':args.sheet,'formula_cells':sum(map(len,updates.values())),'dry_run':args.dry_run},ensure_ascii=False))
        return 0
    report = json.loads(args.input.read_text())
    sheet = args.sheet or f"商品調査_{report['seller']}"
    exists = sheet in repository.sheet_titles()
    values = repository.read_values(sheet) if exists else repository.read_values('優先')[:3]
    updates = plan_seller_append(values,report['products'],report['seller'],date.fromisoformat(report.get('surveyed_on',date.today().isoformat())))
    if not args.dry_run and updates:
        if not exists:
            worksheet = repository.spreadsheet.add_worksheet(title=sheet,rows=max(100,len(updates)+3),cols=max(map(len,values)))
            worksheet.update(values,range_name='A1',value_input_option='USER_ENTERED')
            worksheet.freeze(rows=3)
        repository.ensure_rows(sheet,max(updates))
        repository.apply_updates(sheet,updates)
    print(json.dumps({'sheet':sheet,'added':len(updates),'rows':list(updates),'dry_run':args.dry_run},ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
