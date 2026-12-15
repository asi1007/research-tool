from collections.abc import Callable
from datetime import date, timedelta, timezone
from src.domain.value_objects.asin import Asin
from src.infrastructure.keepa_client import KEEPA_EPOCH
from src.usecases.rival_metrics import NEW_INDEX, REVIEW_COUNT_INDEX

JST = timezone(timedelta(hours=9))
FIELDS = {"新品価格": NEW_INDEX, "Prime限定価格": 33, "売れ筋順位": 3, "評価件数": REVIEW_COUNT_INDEX}
SOLD = "過去1か月の購入表示"

def product_id(raw: str) -> Asin:
    value = Asin.parse(raw) or Asin.parse("https://" + raw)
    if not value:
        raise ValueError("ASINまたは商品URLを指定してください")
    return value

def local_day(minutes: int) -> date:
    return (KEEPA_EPOCH + timedelta(minutes=minutes)).astimezone(JST).date()

def daily(events: list[int], end: date, days: int) -> list[int | None]:
    changes = {local_day(m): v if v >= 0 else None for m,v in zip(events[::2],events[1::2])}
    start = end - timedelta(days=days-1)
    previous = max((day for day in changes if day < start), default=None)
    value = changes.get(previous)
    result = []
    for offset in range(days):
        value = changes.get(start+timedelta(days=offset),value)
        result.append(value)
    return result

def compare(ids: list[Asin], fetch: Callable[[list[Asin]], list[dict]], end: date, days: int) -> list[dict]:
    products = {p["asin"]:p for p in fetch(ids)}
    results = []
    for asin in ids:
        p = products[asin.value]
        csv = dict(enumerate(p.get("csv") or []))
        events = {name:csv.get(i) or [] for name,i in FIELDS.items()}
        events[SOLD] = p.get("monthlySoldHistory") or []
        last = local_day(p["lastUpdate"])
        gap = min(days,max(0,(end-last).days))
        series = {k:daily(v,end,days)[:days-gap]+[None]*gap for k,v in events.items()}
        categories = p.get("categoryTree") or []
        category = next((c["name"] for c in categories if c["catId"] == p.get("salesRankReference")), "分類未確認")
        results.append(dict(url=asin.amazon_url,title=p["title"],category=category,
                            series=series,updated=str(last),images=[i["l"] for i in p.get("images") or [] if i.get("l")]))
    return results
