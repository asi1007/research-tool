from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv

from fill_keywords import build_repository
from src.domain.value_objects.asin import Asin
from src.infrastructure.column_codes import ColumnCodes
from src.infrastructure.sheet_repository import GoogleSheetRepository
from src.infrastructure.logging_config import configure_logging
from src.usecases.supplier_duplicates import supplierless_duplicate_rows, retained_row_facts, same_supplier_duplicate_rows
from update_research import LOCK_PATH, acquire_lock

logger = logging.getLogger('drop_supplierless_duplicates')


def run(repository: GoogleSheetRepository, targets: set[str], sheets: list[str], apply: bool, same_suppliers: bool = False) -> None:
    backup = {}
    for sheet in sheets:
        values = repository.read_values(sheet)
        rows = same_supplier_duplicate_rows(values,targets) if same_suppliers else supplierless_duplicate_rows(values,targets)
        codes = ColumnCodes(values)
        ai = codes.index_of('ASIN_SELL')
        report = {'sheet':sheet,'rows':rows,'products':[Asin.parse(values[row-1][ai]).amazon_url for row in rows]}
        logger.info('重複行の削除候補',extra={'context':report})
        if not apply or not rows:
            continue
        backup[sheet] = values
        path = Path('data') / f'supplierless_duplicates_{datetime.now():%Y%m%d_%H%M%S}.json'
        path.write_text(json.dumps(backup,ensure_ascii=False))
        latest = repository.read_values(sheet)
        if latest != values:
            raise RuntimeError('シートが変更されたため削除を中止しました')
        repository.delete_rows(sheet,rows)
        actual = repository.read_values(sheet)
        expected = [row for i,row in enumerate(values,1) if i not in rows]
        while expected and not any(str(cell).strip() for cell in expected[-1]):
            expected.pop()
        if retained_row_facts(actual) != retained_row_facts(expected):
            raise RuntimeError('削除後の値が想定と一致しません')
        logger.info('重複行の削除検証済み',extra={'context':{'sheet':sheet,'removed':len(rows)}})


def main() -> None:
    parser = argparse.ArgumentParser(description='同一タブ内の重複ASINについて仕入先のない行だけを削除する')
    parser.add_argument('asins',nargs='+')
    parser.add_argument('--sheet',action='append',required=True)
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--same-suppliers',action='store_true',help='仕入先URLが同一、または他行に全候補が含まれる重複行を削除する')
    args = parser.parse_args()
    configure_logging(logging.INFO)
    load_dotenv(Path(__file__).parent / '.env')
    lock = acquire_lock(LOCK_PATH)
    if lock is None:
        raise RuntimeError('別のOEM更新処理が実行中です')
    try:
        run(build_repository(), {asin.upper() for asin in args.asins}, args.sheet, args.apply, args.same_suppliers)
    finally:
        lock.close()


if __name__ == '__main__':
    main()
