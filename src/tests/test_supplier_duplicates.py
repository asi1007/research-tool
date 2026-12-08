from src.usecases.supplier_duplicates import supplierless_duplicate_rows


def table(rows: list[list]) -> list[list]:
    return [['ASIN_SELL','LINK_LOWEST','LINK_BUY_OTHER1','LINK_BUY_OTHER2'],[],[],*rows]


def test_remove_only_rows_without_supplier_when_same_asin_has_supplier() -> None:
    values=table([['B0H6F8VSK9','','',''],['https://www.amazon.co.jp/dp/B0H6F8VSK9','','https://detail.1688.com/offer/123456789.html','']])
    assert supplierless_duplicate_rows(values,{'B0H6F8VSK9'}) == [4]


def test_preserve_both_supplier_rows_and_groups_without_any_supplier() -> None:
    assert supplierless_duplicate_rows(table([['B0H6F8VSK9','one'],['B0H6F8VSK9','two']]),{'B0H6F8VSK9'}) == []
    assert supplierless_duplicate_rows(table([['B0H6F8VSK9'],['B0H6F8VSK9']]),{'B0H6F8VSK9'}) == []


def test_preserve_unique_and_unrequested_asins() -> None:
    values=table([['B0H6F8VSK9'],['B098D79MQB'],['B098D79MQB','supplier']])
    assert supplierless_duplicate_rows(values,{'B0H6F8VSK9'}) == []


def test_missing_supplier_columns_is_not_proof_of_empty_supplier() -> None:
    assert supplierless_duplicate_rows([['ASIN_SELL'],[],[],['B0H6F8VSK9'],['B0H6F8VSK9']],{'B0H6F8VSK9'}) == []


def test_deletion_verification_allows_formula_row_references_to_follow_deletion() -> None:
    from src.usecases.supplier_duplicates import retained_row_facts
    before = [['B0H6F8VSK9','=A5*10','supplier'],['B098D79MQB','=A6*10','']]
    after = [['B0H6F8VSK9','=A4*10','supplier'],['B098D79MQB','=A5*10','']]
    assert retained_row_facts(before) == retained_row_facts(after)
    assert retained_row_facts(before) != retained_row_facts([['B0H6F8VSK9','=A4*10','other']])


def test_same_suppliers_ignore_order_duplicate_links_and_tracking_parameters() -> None:
    from src.usecases.supplier_duplicates import same_supplier_duplicate_rows
    a='https://detail.1688.com/offer/123456789.html'
    b='https://detail.1688.com/offer/987654321.html'
    values=table([['B0H6F8VSK9',a+'?from=test',b],['B0H6F8VSK9',b,a,a]])
    assert same_supplier_duplicate_rows(values,{'B0H6F8VSK9'}) == [4]


def test_supplier_subset_keeps_row_with_all_supplier_candidates() -> None:
    from src.usecases.supplier_duplicates import same_supplier_duplicate_rows
    a='https://detail.1688.com/offer/123456789.html'
    b='https://detail.1688.com/offer/987654321.html'
    values=table([['B0H6F8VSK9',a,b],['B0H6F8VSK9',a]])
    assert same_supplier_duplicate_rows(values,{'B0H6F8VSK9'}) == [5]


def test_empty_supplier_rows_are_not_same_supplier_duplicates() -> None:
    from src.usecases.supplier_duplicates import same_supplier_duplicate_rows
    assert same_supplier_duplicate_rows(table([['B0H6F8VSK9'],['B0H6F8VSK9']]),{'B0H6F8VSK9'}) == []


def test_partially_overlapping_supplier_sets_preserve_both_rows() -> None:
    from src.usecases.supplier_duplicates import same_supplier_duplicate_rows
    a='https://detail.1688.com/offer/123456789.html'
    b='https://detail.1688.com/offer/987654321.html'
    c='https://detail.1688.com/offer/111111111.html'
    assert same_supplier_duplicate_rows(table([['B0H6F8VSK9',a,b],['B0H6F8VSK9',a,c]]),{'B0H6F8VSK9'}) == []
