from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from dotenv import load_dotenv

from src.infrastructure.env import require_env
from src.infrastructure.logging_config import configure_logging
from src.infrastructure.row_location_repository import RowLocationRepository
from src.infrastructure.sheet_repository import GoogleSheetRepository
from src.usecases.locate_rows import locate, product_key

ROOT = Path(__file__).resolve().parent
logger = logging.getLogger(__name__)


def main() -> int:
    parser = argparse.ArgumentParser(description='OEM全タブからASIN・Amazon URL・1688 URLのセル位置を一括検索（読取専用）')
    parser.add_argument('queries', nargs='+')
    args = parser.parse_args()
    configure_logging()
    try:
        for query in args.queries:
            product_key(query)
        load_dotenv(ROOT / '.env')
        spreadsheet_id = require_env('RESEARCH_SPREADSHEET_ID')
        repository = GoogleSheetRepository(
            str(ROOT / require_env('SERVICE_ACCOUNT_FILE')), spreadsheet_id,
        )
        columns = RowLocationRepository(repository.spreadsheet).read_columns()
        results = locate(args.queries, columns, spreadsheet_id)
        print(json.dumps({'results': results}, ensure_ascii=False, indent=2))
        return 0 if all(result['matches'] for result in results) else 2
    except ValueError as error:
        logger.error(str(error))
        return 1
    except Exception as error:
        logger.error('OEM位置検索に失敗しました', extra={'context': {'error_type': type(error).__name__}})
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
