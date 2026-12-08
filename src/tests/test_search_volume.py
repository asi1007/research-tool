import pytest

from src.usecases.search_volume import parse_volumes, plan_volume_updates, pending_keywords


def sheet(rows: list[list]) -> list[list]:
    return [['ASIN_SELL', 'NOTE_BUY_OTHER3', 'NOTE_BUY_OTHER4'], ['ASIN', '検索ワード', '検索数'], ['', '', ''], *rows]


def test_preserves_keyword_order_missing_and_real_zero() -> None:
    values = sheet([['B0HCLGLF6W', '金属\n耳かき\n未収録', '']])
    volumes = parse_volumes({'code':'OK','data':{'items':[{'keyword':'耳かき','searches':1231,'month':'2026.10'},{'keyword':'金属','searches':0,'month':'2026.10'}]}}, '2026.10')
    updates = plan_volume_updates(values, volumes)
    assert updates == {4: {2: '0\n1231\n未取得'}}


def test_does_not_overwrite_existing_or_unrelated_words() -> None:
    values = sheet([['B0HCLGLF6W','耳かき','500'],['B0H298CR1X','綿棒','']])
    assert pending_keywords(values) == ['綿棒']
    assert plan_volume_updates(values, {'粘着綿棒':100}) == {5:{2:'未取得'}}


def test_rejects_api_failure_and_mixed_month() -> None:
    with pytest.raises(ValueError):
        parse_volumes({'code':'DENIED'}, '2026.10')
    with pytest.raises(ValueError):
        parse_volumes({'code':'OK','data':{'items':[{'keyword':'耳かき','searches':100,'month':'2026.09'}]}}, '2026.10')


def test_relocated_and_duplicate_asin_rows_are_not_guessed() -> None:
    values = sheet([['B0HCLGLF6W','耳かき',''],['B0HCLGLF6W','綿棒','']])
    assert plan_volume_updates(values, {'耳かき':1,'綿棒':2}) == {}


def test_keyword_matching_is_exact_and_preserves_no_data() -> None:
    response = {'code':'OK','data':{'items':[{'keyword':'耳かき','searches':None,'month':'2026.10'},{'keyword':'耳かき 金属','searches':1,'month':'2026.10'}]}}
    assert parse_volumes(response, '2026.10') == {'耳かき 金属':1}


def test_browser_session_transport_paginates_and_filters_related_words() -> None:
    import asyncio
    from src.infrastructure.sellersprite_volume_client import SellerSpriteVolumeClient

    class Page:
        def __init__(self) -> None:
            self.pages = []

        async def evaluate(self, source: str, payload: dict) -> dict:
            self.pages.append(payload['pageNum'])
            items = [{'keyword':'耳かき','searches':1231,'month':'2026.10'}] if payload['pageNum'] == 1 else [{'keyword':'別の語','searches':9,'month':'2026.10'}]
            return {'status':200,'payload':{'code':'OK','data':{'total':51,'items':items}}}

    page = Page()
    result = asyncio.run(SellerSpriteVolumeClient(page, '2026.10').fetch(['耳かき']))
    assert result == {'耳かき':1231}
    assert page.pages == [1,2]


def test_supplement_without_current_month_volume_is_not_real_zero() -> None:
    payload = {'code':'OK','data':{'items':[{'keyword':'未収録','searches':0,'month':'2026.10','supplement':'Y'}]}}
    assert parse_volumes(payload, '2026.10') == {}


def test_取得中に検索ワードが変わった行を未取得で埋めない() -> None:
    values = sheet([['B000000001', '新しい語', '']])
    assert plan_volume_updates(values, {'耳かき': 1231}, queried_keywords={'耳かき'}) == {}
