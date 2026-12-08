import pytest

from src.usecases.sort_oem import order_groups


def test_minimum_cost_orders_groups_and_sales_orders_members():
    groups = [{"name": "A", "members": ["a", "b"]}, {"name": "B", "members": ["c", "d"]}]
    metrics = {"a": (100, 2), "b": (10, 9), "c": (30, 4), "d": (20, 8)}
    assert order_groups(groups, metrics) == ["b", "a", "d", "c"]


def test_equal_keys_keep_input_order_and_zero_sales_is_valid():
    groups = [{"members": ["a", "b"]}, {"members": ["c"]}]
    assert order_groups(groups, {"a": (10, 0), "b": (10, 0), "c": (10, 0)}) == ["a", "b", "c"]


def test_unknown_cost_uses_known_minimum_and_unknown_groups_follow_zero():
    groups = [{"members": ["a", "b"]}, {"members": ["c"]}, {"members": ["d"]}]
    assert order_groups(groups, {"a": (None, 9), "b": (10, 4), "c": (None, 8), "d": (0, 0)}) == ["d", "a", "b", "c"]


def test_unknown_sales_follow_known_sales_without_becoming_zero():
    assert order_groups([{"members": ["a", "b", "c"]}], {
        "a": (5, None), "b": (5, 0), "c": (5, 3)}) == ["c", "b", "a"]


def test_duplicates_are_rejected():
    with pytest.raises(ValueError):
        order_groups([{"members": ["a", "a"]}], {"a": (10, 4)})


def test_prepare_uses_named_columns_and_evaluated_costs():
    from sort_oem import prepare
    records = [{'id': key, 'sheet': '調査', 'row': row, 'block': key, 'scope': '調査'}
               for key, row in [('a', 4), ('b', 5), ('c', 6)]]
    snapshot = {'records': records}
    rows = [['OTHER', 'COST', 'SALES'], ['', '原価', '販売数\n/FBA数'], [],
            ['', 100, 2], ['', 10, 9], ['', 20, 4]]
    groups = [{'members': ['a', 'b']}, {'members': ['c']}]
    assert prepare(snapshot, groups, {'調査': rows}) == {'groups': [{'name': '調査', 'members': ['b', 'a', 'c']}]}


def test_prepare_accepts_current_oem_monthly_quantity_header():
    from sort_oem import prepare
    records = [{'id': key, 'sheet': '調査', 'row': row, 'block': key, 'scope': '調査'}
               for key, row in [('a', 4), ('b', 5)]]
    rows = [['COST', 'NOTE_BUY_OTHER7'], ['', ''], ['原価', '数量'], [10, 2], [10, 5]]
    assert prepare({'records': records}, [{'members': ['a', 'b']}], {'調査': rows}) == {
        'groups': [{'name': '調査', 'members': ['b', 'a']}]}


def test_prepare_preserves_unselected_note_rows_at_original_positions():
    from sort_oem import prepare
    records = [{'id': key, 'sheet': '調査', 'row': row, 'block': key, 'scope': '調査'}
               for key, row in [('a', 4), ('note', 5), ('b', 6)]]
    rows = [['COST', 'NOTE_BUY_OTHER7'], ['', ''], ['原価', '数量'], [20, 2], ['注記', ''], [10, 5]]
    assert prepare({'records': records}, [{'members': ['a']}, {'members': ['b']}], {'調査': rows}) == {
        'groups': [{'name': '調査', 'members': ['b', 'note', 'a']}]}


def test_numeric_measurement_accepts_explicit_numbers_without_estimating_text():
    from src.usecases.sort_oem import numeric_measurement
    assert numeric_measurement('５０') == 50
    assert numeric_measurement('1,200.5') == 1200.5
    assert numeric_measurement('全サイズあわせて\n500くらい') is None
    assert numeric_measurement('#N/A ()') is None
    assert numeric_measurement('1,2') is None
    assert numeric_measurement(True) is None
