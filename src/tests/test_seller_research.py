from datetime import date
import pytest
from src.usecases.seller_research import seller_id_from_url, plan_seller_append


def test_seller_url_requires_amazon_and_explicit_seller():
    assert seller_id_from_url('https://www.amazon.co.jp/s?me=A21RXK6ZU361RS') == 'A21RXK6ZU361RS'
    for url in ['https://evil.test/s?me=A21RXK6ZU361RS','https://www.amazon.co.jp/s?k=abc']:
        with pytest.raises(ValueError):
            seller_id_from_url(url)


def test_append_preserves_existing_rows_and_uses_reordered_codes():
    values = [['NOTE_BUY_OTHER2','TITLE_SELL','ASIN_SELL','PRICE_SELL'],[],[],['old','','B012345678'],['formula']]
    products = [{'asin':'B012345678','title':'old'}, {'asin':'B087654321','title':'new','price':750,'sales_badge':'500点以上','rating':'4.2','reviews':'449'}]
    updates = plan_seller_append(values, products, 'A21RXK6ZU361RS', date(2026,11,5))
    assert list(updates) == [6]
    assert updates[6][2] == '=HYPERLINK("https://www.amazon.co.jp/dp/B087654321","B087654321")'
    assert updates[6][3] == 750
    assert '500点以上' in updates[6][0]
    assert '2026-11-05' in updates[6][0]


def test_imported_hyperlink_is_not_added_again():
    first = plan_seller_append([['ASIN_SELL','NOTE_BUY_OTHER2'],[],[]], [{'asin':'B087654321'}], 'A21RXK6ZU361RS', date.today())
    row = [first[4][0], first[4][1]]
    assert plan_seller_append([['ASIN_SELL','NOTE_BUY_OTHER2'],[],[],row], [{'asin':'B087654321'}], 'A21RXK6ZU361RS',date.today()) == {}


def test_formula_templates_rebase_columns_and_rows_without_purchase_price():
    from src.usecases.seller_research import plan_seller_formulas
    source = [['ASIN_SELL','PRICE_SELL','NOTE_BUY_OTHER7','NOTE_BUY_OTHER8','PRICE_LOWEST'],[],[],['B087654321',750,500,'=B4*C4','=B4*2']]
    target = [['NOTE_BUY_OTHER8','ASIN_SELL','NOTE_BUY_OTHER7','PRICE_SELL','PRICE_LOWEST'],[],[],['','https://www.amazon.co.jp/dp/B087654321']]
    assert plan_seller_formulas(target,source) == {4:{0:'=D4*C4'}}
