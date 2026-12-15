from pathlib import Path
from datetime import date
from src.usecases.rival_compare import daily, compare, product_id

def test_tokyo_day_and_missing() -> None:
    assert daily([899, 900, 900, 800, 1000, -1, 2400, 500], date(2011,1,4), 5) == [None,900,None,500,500]

def test_no_history() -> None:
    assert daily([], date.today(),90) == [None]*90

def test_reordered_response() -> None:
    ids = [product_id("amazon.co.jp/dp/B000000001/ref=x"),product_id("B000000002")]
    data = [{"asin":a.value,"csv":[None,[900,398],None,[900,200]],"lastUpdate":1000,"title":"test"} for a in ids[::-1]]
    result = compare(ids,lambda _:data,date(2011,1,3),3)
    assert result[0]["url"] == ids[0].amazon_url
    assert result[0]["series"]["新品価格"] == [None,398,None]
    assert result[0]["series"]["評価件数"] == [None]*3

def test_previous_change_and_no_future_leak() -> None:
    assert daily([0, 398, 7200, 317],date(2011,1,5),2) == [398,398]

def test_report_payload_is_inert(tmp_path: Path) -> None:
    from rival_compare import render
    import json
    page = tmp_path/"comparison.html"
    data = {"notes":{"head":"</script>"}}
    render(page,data)
    assert json.loads(page.read_text().split('id="payload">')[1].split('</script>')[0]) == data
