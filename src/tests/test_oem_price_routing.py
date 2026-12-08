import pytest

from src.usecases.oem_price_routing import route_groups

SHEETS = ['自動調査500円以下', '自動調査500円-700円', '自動調査700円-1000円']


def test_group_routes_by_lowest_price_and_preserves_order() -> None:
    routes = route_groups(SHEETS, [['A', 'B', 'C'], ['D']], {
        'A': 979, 'B': 549, 'C': 890, 'D': 500,
    })
    assert [(r.destination, r.minimum_yen, r.asins) for r in routes] == [
        ('自動調査500円-700円', 549, ['A', 'B', 'C']),
        ('自動調査500円以下', 500, ['D']),
    ]


@pytest.mark.parametrize('prices', [{}, {'A': 0}, {'A': '#N/A'}, {'A': True}])
def test_missing_or_invalid_price_stops_routing(prices: dict[str, object]) -> None:
    with pytest.raises(ValueError, match='A'):
        route_groups(SHEETS, [['A']], prices)


def test_duplicate_group_membership_is_rejected() -> None:
    with pytest.raises(ValueError, match='重複'):
        route_groups(SHEETS, [['A'], ['A']], {'A': 500})
