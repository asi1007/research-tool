from __future__ import annotations

from src.domain.entities.product_info import ProductInfo
from src.infrastructure.column_mapper import ColumnMapper

# 取得できた値が0でも書き込む項目。空欄のままだと未取得と区別できず毎回再取得されるため。
# 手数料は含めない。Amazonは販売時に必ず販売手数料を取るため0は正当な値になりえず、
# カート価格が無い・手数料APIが失敗したときの0を書くと利益が過大に出る。
# quantity は monthly_sold と同じ値（月間販売数）を書くため、0を正当な値として扱う。
ZERO_WRITABLE_FIELDS = frozenset(
    {"buy_box_price", "monthly_sold", "quantity", "international_shipping"}
)


class RowUpdatePlanner:
    def __init__(self, mapper: ColumnMapper, overwrite: bool) -> None:
        self.mapper = mapper
        self.overwrite = overwrite

    def needs_fetch(self, row: list) -> bool:
        return self.overwrite or bool(self.blank_fields(row))

    def blank_fields(self, row: list) -> frozenset[str]:
        return frozenset(field for field in self.mapper.writable_fields() if self._is_blank(row, field))

    def unavailable_fields(self, product: ProductInfo, international_shipping: int) -> frozenset[str]:
        values = self._product_values(product, international_shipping)
        return frozenset(field for field, value in values.items() if not self._is_writable(field, value))

    def plan(self, row: list, product: ProductInfo, international_shipping: int) -> dict[int, object]:
        if not product.is_fetched:
            return {}

        values = self._product_values(product, international_shipping)

        updates: dict[int, object] = {}
        for field, value in values.items():
            column = self.mapper.column_index(field)
            if column is None or not self._is_writable(field, value):
                continue
            if product.lookup_incomplete and value == 0:
                continue
            if not self.overwrite and not self._is_blank(row, field):
                continue
            updates[column] = value
        return updates

    def _is_writable(self, field: str, value: object) -> bool:
        if field in ZERO_WRITABLE_FIELDS:
            return value is not None
        return bool(value)

    def _product_values(self, product: ProductInfo, international_shipping: int) -> dict[str, object]:
        return {
            "title": product.title,
            "image": product.image_formula,
            "release_date": product.release_date,
            "buy_box_price": product.buy_box_price,
            "monthly_sold": product.monthly_sold,
            "quantity": product.monthly_sold,
            "size_length": product.size.length_mm,
            "size_width": product.size.width_mm,
            "size_height": product.size.height_mm,
            "weight": product.weight_grams,
            "category": product.category,
            "referral_fee": product.referral_fee,
            "fba_fee": product.fba_fee,
            "international_shipping": international_shipping,
        }

    def _is_blank(self, row: list, field: str) -> bool:
        column = self.mapper.column_index(field)
        if column is None:
            return False
        value = row[column] if column < len(row) else ""
        return str(value).strip() == ""
