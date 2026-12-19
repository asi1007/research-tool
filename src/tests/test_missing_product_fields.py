import logging
from datetime import date
from pathlib import Path

import pytest

from src.domain.entities.product_info import ProductInfo
from src.domain.value_objects.asin import Asin
from src.infrastructure.sheet_repository import SheetTable
from src.infrastructure.shipping_calculator import InternationalShippingCalculator
from src.usecases.bulk_fetch_products import BulkFetchProductsUseCase


class Sheet:
    def __init__(self, *rows: list[str]) -> None:
        self.rows = list(rows)
        self.written: dict[int, dict[int, object]] = {}

    def read_values(self, sheet_name: str) -> list[list[str]]:
        return [[], [], ["ASIN", "商品名", "発売日", "重量"], *self.rows]

    def read_table(self, sheet_name: str) -> SheetTable:
        return SheetTable(self.read_values(sheet_name))

    def apply_updates(self, sheet_name: str, updates: dict[int, dict[int, object]]) -> int:
        self.written.update(updates)
        return sum(map(len, updates.values()))


class Products:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.incomplete = False

    def fetch(self, asin: Asin) -> ProductInfo:
        self.calls.append(str(asin))
        product = ProductInfo(asin=asin, title="取得した商品名", weight_grams=50)
        product.lookup_incomplete = self.incomplete
        return product


def lookup(path: Path, sheet: Sheet, products: Products, day: int = 1,
           book: str = "OEM", **options: bool) -> BulkFetchProductsUseCase:
    from src.infrastructure.missing_product_fields import SqliteMissingProductFields

    return BulkFetchProductsUseCase(
        sheet, products, InternationalShippingCalculator(7.0, 21.0), interval_seconds=0,
        missing_fields=SqliteMissingProductFields(path, book, today=lambda: date(2026, 12, day)),
        **options,
    )


def test_未提供の発売日は別プロセスでも同日中は繰り返さず翌日再取得(tmp_path: Path) -> None:
    cache = tmp_path / "new" / "fields.db"
    sheet, products = Sheet(["B000000001", "既存", "", "80"]), Products()
    lookup(cache, sheet, products).execute("優先")
    result = lookup(cache, sheet, products).execute("移動後")
    assert (result.fetched, result.deferred, result.already_filled) == (0, 1, 0)
    lookup(cache, sheet, products, day=2).execute("移動後")
    assert products.calls == ["B000000001"] * 2
    assert sheet.written == {}


def test_元の行番号や取得上限に依存せず新しい空欄は補完する(tmp_path: Path) -> None:
    cache = tmp_path / "fields.db"
    sheet, products = Sheet(["B000000001", "既存", "", "80"]), Products()
    lookup(cache, sheet, products).execute("優先")
    sheet.rows.append(["B000000002", "", "", ""])
    lookup(cache, sheet, products).execute("優先", limit=1)
    assert products.calls == ["B000000001", "B000000002"]
    assert sheet.written == {5: {1: "取得した商品名", 3: 50}}
    sheet.rows.reverse()
    sheet.rows[1][-1] = ""
    lookup(cache, sheet, products).execute("優先")
    assert sheet.written[5] == {3: 50}


@pytest.mark.parametrize("option", ["dry_run", "count_only", "incomplete"])
def test_確認だけの実行や一時エラーを未提供扱いにしない(tmp_path: Path, option: str) -> None:
    cache = tmp_path / "fields.db"
    sheet, products = Sheet(["B000000001", "既存", "", "80"]), Products()
    products.incomplete = option == "incomplete"
    job = lookup(cache, sheet, products, dry_run=option == "dry_run")
    if option == "count_only":
        assert job.count_targets("優先").fetched == 1
    else:
        job.execute("優先")
    assert not cache.exists()
    assert lookup(cache, sheet, products).execute("優先").fetched == 1


def test_別ブックや明示的な再取得は待たない(tmp_path: Path) -> None:
    cache = tmp_path / "fields.db"
    sheet, products = Sheet(["B000000001", "既存", "", "80"]), Products()
    lookup(cache, sheet, products).execute("優先")
    assert lookup(cache, sheet, products, book="別").execute("優先").fetched == 1
    assert lookup(cache, sheet, products, overwrite=True).execute("優先").fetched == 1
    assert lookup(cache, sheet, products, refresh_missing=True).execute("優先").fetched == 1


def test_同じASINが複数行あっても1回だけ問い合わせる(tmp_path: Path) -> None:
    sheet = Sheet(["B000000001", "既存", "", "80"], ["B000000001", "既存", "", "80"])
    products = Products()
    lookup(tmp_path / "fields.db", sheet, products).execute("優先")
    assert products.calls == ["B000000001"]


def test_重複で転記を見送ったセルを実績ログに含めない(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    sheet = Sheet(["B000000001", "", "", "80"], ["B000000001", "既存", "", "80"])
    with caplog.at_level(logging.INFO):
        result = lookup(tmp_path / "fields.db", sheet, Products()).execute("優先")
    assert result.failed == ["B000000001"]
    log = next(r for r in caplog.records if r.message == "シートへ書き込み")
    assert log.context["cells"] == result.updated_cells == 0


def test_前回空欄でなかった発売日は同日中も再照会できる(tmp_path: Path) -> None:
    cache = tmp_path / "fields.db"
    sheet, products = Sheet(["B000000001", "", "2025-01-01", "80"]), Products()
    lookup(cache, sheet, products).execute("優先")
    sheet.rows[0][1:3] = ["取得した商品名", ""]
    assert lookup(cache, sheet, products).execute("優先").fetched == 1
    assert lookup(cache, sheet, products).execute("優先").deferred == 1


def test_同じ商品の異なる未提供項目を両方覚える(tmp_path: Path) -> None:
    class NoWeight(Products):
        def fetch(self, asin: Asin) -> ProductInfo:
            return ProductInfo(asin=asin, title="商品")

    cache = tmp_path / "fields.db"
    sheet = Sheet(["B000000001", "既存", "", "80"], ["B000000001", "既存", "2025-01-01", ""])
    lookup(cache, sheet, NoWeight()).execute("優先")
    assert lookup(cache, sheet, NoWeight()).count_targets("優先").deferred == 2
