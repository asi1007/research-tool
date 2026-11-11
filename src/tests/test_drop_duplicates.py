from __future__ import annotations

from src.usecases.drop_duplicates import DuplicateRow, rows_to_remove


def _row(n: int, raw: str = "", filled: int = 0) -> DuplicateRow:
    return DuplicateRow(row_number=n, raw_asin=raw or f"B{n:09d}", filled_cells=filled, has_title=True)


class TestRowsToRemove:
    def test_中身の多い行を残して空の行を消す(self) -> None:
        # 片方だけ商品名や仕入先が入っている。埋まっている側が調査済みの行
        rows = [_row(7, filled=2), _row(18, filled=30)]

        assert rows_to_remove(rows) == [7]

    def test_中身が同じなら行番号の大きい方を消す(self) -> None:
        # 後から積まれた行を消す。先にある行が他シートから参照されている可能性が高い
        rows = [_row(10, filled=30), _row(131, filled=30)]

        assert rows_to_remove(rows) == [131]

    def test_中身が同じならURL行を消して素のASIN行を残す(self) -> None:
        rows = [
            DuplicateRow(row_number=13, raw_asin="https://www.amazon.co.jp/dp/B0BSGTW7W9", filled_cells=30, has_title=True),
            DuplicateRow(row_number=19, raw_asin="B0BSGTW7W9", filled_cells=30, has_title=True),
        ]

        assert rows_to_remove(rows) == [13]

    def test_中身の差はURLかどうかより優先する(self) -> None:
        # URL 行にだけ調査結果が入っているなら、そちらを残す
        rows = [
            DuplicateRow(row_number=13, raw_asin="https://www.amazon.co.jp/dp/B0BSGTW7W9", filled_cells=30, has_title=True),
            DuplicateRow(row_number=19, raw_asin="B0BSGTW7W9", filled_cells=1, has_title=True),
        ]

        assert rows_to_remove(rows) == [19]

    def test_3行以上でも残すのは1行だけ(self) -> None:
        rows = [_row(14, filled=30), _row(16, filled=30), _row(69, filled=30), _row(70, filled=30)]

        assert rows_to_remove(rows) == [16, 69, 70]

    def test_重複していなければ何も消さない(self) -> None:
        assert rows_to_remove([_row(4, filled=30)]) == []


class TestTitleFirst:
    def test_商品名が空の行はセル数が多くても消す(self) -> None:
        # 商品名が入っていない行は未取得の行。価格など他の列が埋まっていても調査済みではない
        rows = [
            DuplicateRow(row_number=6, raw_asin="B08WCQK8LP", filled_cells=20, has_title=False),
            DuplicateRow(row_number=18, raw_asin="B08WCQK8LP", filled_cells=8, has_title=True),
        ]

        assert rows_to_remove(rows) == [6]

    def test_どちらも商品名があればセル数で決める(self) -> None:
        rows = [
            DuplicateRow(row_number=7, raw_asin="B0H9S3MYVW", filled_cells=8, has_title=True),
            DuplicateRow(row_number=18, raw_asin="B0H9S3MYVW", filled_cells=30, has_title=True),
        ]

        assert rows_to_remove(rows) == [7]
