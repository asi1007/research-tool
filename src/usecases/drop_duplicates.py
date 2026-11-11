from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DuplicateRow:
    row_number: int
    raw_asin: str
    filled_cells: int
    has_title: bool


def _is_url(raw_asin: str) -> bool:
    return raw_asin.strip().lower().startswith("http")


def _keep_priority(row: DuplicateRow) -> tuple[int, int, int, int]:
    # 商品名の無い行は未取得。価格など他の列が埋まっていても調査済みではないので先に落とす。
    # 次に調査結果の多い行、素の ASIN 行（URL 行は見ただけでは重複と気づけない）、
    # 最後に先にある行（後から積まれた行を消す）
    return (
        0 if row.has_title else 1,
        -row.filled_cells,
        1 if _is_url(row.raw_asin) else 0,
        row.row_number,
    )


def rows_to_remove(rows: list[DuplicateRow]) -> list[int]:
    if len(rows) <= 1:
        return []

    keep = min(rows, key=_keep_priority)
    return sorted(row.row_number for row in rows if row.row_number != keep.row_number)
