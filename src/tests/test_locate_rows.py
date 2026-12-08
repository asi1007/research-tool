from unittest.mock import Mock

import pytest

from src.usecases.locate_rows import locate, product_key
from src.infrastructure.row_location_repository import RowLocationRepository


def test_keys_normalize_urls_and_formulas() -> None:
    assert product_key('b012345678') == product_key('https://www.amazon.co.jp/dp/B012345678?th=1')
    assert product_key('=HYPERLINK("https://detail.1688.com/offer/123456789012.html?spm=1","商品")') == ('offer', '123456789012')
    with pytest.raises(ValueError):
        product_key('https://example.com/dp/B012345678')


def test_lookup_keeps_all_matches_and_missing_queries() -> None:
    columns = [
        ('優先', 12, 'D', 'ASIN_SELL', ['https://amazon.co.jp/dp/B012345678', '', 'B012345678']),
        ('リリース', 45, 'Z', 'LINK_LOWEST', ['=HYPERLINK("https://detail.1688.com/offer/123456789012.html?x=1","購入")']),
    ]
    result = locate(['B012345678', 'https://detail.1688.com/offer/123456789012.html', 'B099999999'], columns, 'book')
    assert [m['row'] for m in result[0]['matches']] == [4, 6]
    assert result[0]['matches'][0]['cell_url'].endswith('?gid=12&range=D4')
    assert result[1]['matches'][0]['column_code'] == 'LINK_LOWEST'
    assert result[2]['matches'] == []
    assert result[0]['product_url'] == 'https://www.amazon.co.jp/dp/B012345678'


def test_batch_reader_resolves_moved_columns_and_skips_non_product_tabs() -> None:
    spreadsheet = Mock()
    spreadsheet.worksheets.return_value = [Mock(title='優先', id=12), Mock(title='メモ', id=13)]
    spreadsheet.values_batch_get.side_effect = [
        {'valueRanges': [{'values': [['', 'LINK_LOWEST', '', 'ASIN_SELL']]}, {'values': [['メモ']]}]},
        {'valueRanges': [{'values': [['url']]}, {'values': [['asin'], [], ['other']]}]},
    ]
    result = RowLocationRepository(spreadsheet).read_columns()
    assert result == [('優先', 12, 'B', 'LINK_LOWEST', ['url']), ('優先', 12, 'D', 'ASIN_SELL', ['asin', '', 'other'])]
    assert spreadsheet.values_batch_get.call_count == 2
    assert spreadsheet.values_batch_get.call_args.args[0] == ["'優先'!B4:B", "'優先'!D4:D"]


def test_cli_reports_missing_without_treating_it_as_api_failure(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import json
    import locate_rows

    monkeypatch.setattr('sys.argv', ['locate_rows.py', 'B012345678', 'B099999999'])
    monkeypatch.setattr(locate_rows, 'configure_logging', lambda: None)
    monkeypatch.setattr(locate_rows, 'load_dotenv', lambda _: None)
    monkeypatch.setattr(locate_rows, 'require_env', lambda name: 'book' if name == 'RESEARCH_SPREADSHEET_ID' else 'account.json')
    monkeypatch.setattr(locate_rows, 'GoogleSheetRepository', Mock())
    reader = Mock()
    reader.read_columns.return_value = [('優先', 12, 'D', 'ASIN_SELL', ['B012345678'])]
    monkeypatch.setattr(locate_rows, 'RowLocationRepository', Mock(return_value=reader))
    assert locate_rows.main() == 2
    result = json.loads(capsys.readouterr().out)['results']
    assert result[0]['matches'][0]['cell'] == 'D4'
    assert result[1]['matches'] == []


def test_cli_api_failure_does_not_return_missing(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    import locate_rows

    monkeypatch.setattr('sys.argv', ['locate_rows.py', 'B012345678'])
    monkeypatch.setattr(locate_rows, 'configure_logging', lambda: None)
    monkeypatch.setattr(locate_rows, 'load_dotenv', lambda _: None)
    monkeypatch.setattr(locate_rows, 'require_env', lambda _: 'book')
    monkeypatch.setattr(locate_rows, 'GoogleSheetRepository', Mock(side_effect=RuntimeError('secret-marker')))
    assert locate_rows.main() == 1
    assert capsys.readouterr().out == ''


def test_cli_invalid_input_stops_before_api(monkeypatch: pytest.MonkeyPatch) -> None:
    import locate_rows

    monkeypatch.setattr('sys.argv', ['locate_rows.py', 'invalid'])
    monkeypatch.setattr(locate_rows, 'configure_logging', lambda: None)
    repository = Mock()
    monkeypatch.setattr(locate_rows, 'GoogleSheetRepository', repository)
    assert locate_rows.main() == 1
    repository.assert_not_called()
