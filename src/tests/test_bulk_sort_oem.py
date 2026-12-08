import pytest

from src.usecases.bulk_sort_oem import remap_formula, copied_formula, build_bulk_requests


def test_structural_references_follow_original_cells_including_absolute_references():
    formula = '=IF(T4="",NA(),T4+$X$5+W4+"A4")'
    assert remap_formula(formula, {4: 7, 5: 4}) == '=IF(T7="",NA(),T7+$X$4+W7+"A4")'
    assert copied_formula(formula, 3) == '=IF(T7="",NA(),T7+$X$5+W7+"A4")'


def test_rejects_formula_ranges_and_external_sheet_references_before_bulk_sort():
    with pytest.raises(ValueError):
        remap_formula('=SUM(A4:A8)', {4: 8})
    with pytest.raises(ValueError):
        remap_formula("='別タブ'!A4", {4: 8})
    assert remap_formula('=#REF!*A4', {4: 8}) == '=#REF!*A8'


def test_bulk_sort_keeps_headers_and_existing_columns_and_repairs_absolute_reference():
    rows = [['header'], [], [], ['a', 10, '=B4*2', '=$B$4'], ['b', 20, '=B5*2', '=$B$4']]
    requests = build_bulk_requests(10, 4, rows, ['a', 'b'], ['b', 'a'])
    sort = next(r['sortRange'] for r in requests if 'sortRange' in r)
    assert sort['range'] == {'sheetId': 10, 'startRowIndex': 3, 'endRowIndex': 5, 'startColumnIndex': 0, 'endColumnIndex': 5}
    assert requests[-1]['deleteDimension']['range']['startIndex'] == 4
    patches = [r['updateCells'] for r in requests if 'updateCells' in r and r['updateCells']['start']['columnIndex'] < 4]
    assert len(patches) == 2
    assert all(p['rows'][0]['values'][0]['userEnteredValue']['formulaValue'] == '=$B$5' for p in patches)


def test_row_heights_follow_products_instead_of_original_row_positions():
    from src.usecases.bulk_sort_oem import row_height_requests
    req = row_height_requests(10, [{'pixelSize': 70}, {'pixelSize': 120}], ['a', 'b'], ['b', 'a'])
    assert [r['updateDimensionProperties']['properties']['pixelSize'] for r in req] == [120, 70]
    assert req[0]['updateDimensionProperties']['range']['startIndex'] == 3
