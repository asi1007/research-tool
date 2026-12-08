from dataclasses import dataclass

from src.domain.value_objects.discovery_band import band_for_price


@dataclass(frozen=True)
class GroupRoute:
    destination: str
    minimum_yen: int
    asins: list[str]


def route_groups(
    sheet_titles: list[str], groups: list[list[str]], prices: dict[str, object]
) -> list[GroupRoute]:
    routes = []
    seen: set[str] = set()
    for asins in groups:
        if not asins:
            raise ValueError('空のグループがあります')
        group_prices = []
        for asin in asins:
            if asin in seen:
                raise ValueError(f'ASINの指定が重複しています: {asin}')
            seen.add(asin)
            price = prices.get(asin)
            if type(price) not in (int, float) or not (0 < price <= 1_000_000 and int(price) == price):
                raise ValueError(f'有効なカート価格がありません: {asin}')
            group_prices.append(int(price))
        minimum_yen = min(group_prices)
        band = band_for_price(sheet_titles, minimum_yen)
        if band is None:
            raise ValueError(f'{minimum_yen}円に対応する自動調査タブがありません')
        routes.append(GroupRoute(band.sheet, minimum_yen, asins))
    return routes
