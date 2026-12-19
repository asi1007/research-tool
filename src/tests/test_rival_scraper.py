from __future__ import annotations

from pathlib import Path

import pytest

from src.infrastructure.rival_scraper import (
    RANKING_BASE,
    absolute_ranking_url,
    organic_ranks,
    product_url,
    search_url,
)


class TestUrls:
    def test_商品ページのURL(self) -> None:
        assert product_url("B0GZVZYCQP") == "https://www.amazon.co.jp/dp/B0GZVZYCQP"

    def test_検索URLは日本語をエンコードする(self) -> None:
        assert search_url("歯ブラシ置き").startswith("https://www.amazon.co.jp/s?k=%E6%AD%AF")

    def test_検索URLは空白も落とさずエンコードする(self) -> None:
        assert "%20" in search_url("傘 目印") or "+" in search_url("傘 目印")


class TestAbsoluteRankingUrl:
    def test_相対パスにドメインを足す(self) -> None:
        assert absolute_ranking_url("/gp/bestsellers/kitchen/334646011") == (
            "https://www.amazon.co.jp/gp/bestsellers/kitchen/334646011"
        )

    def test_refより後ろは落とす(self) -> None:
        assert absolute_ranking_url("/gp/bestsellers/kitchen/2574218051/ref=pd_zg_hrsr") == (
            "https://www.amazon.co.jp/gp/bestsellers/kitchen/2574218051"
        )

    def test_絶対URLはそのまま(self) -> None:
        url = f"{RANKING_BASE}/gp/bestsellers/kitchen/1"

        assert absolute_ranking_url(url) == url

    def test_見つからなければNone(self) -> None:
        assert absolute_ranking_url("") is None
        assert absolute_ranking_url(None) is None


class TestOrganicRanks:
    def test_スポンサー枠を除いて順位を数える(self) -> None:
        cards = [
            ("B000000001", True, "広告A"),
            ("B000000002", False, "商品B"),
            ("B000000003", True, "広告C"),
            ("B000000004", False, "商品D"),
        ]

        assert organic_ranks(cards) == [
            {"rank": 1, "asin": "B000000002", "title": "商品B"},
            {"rank": 2, "asin": "B000000004", "title": "商品D"},
        ]

    def test_同じASINが二度出たら最初だけ残す(self) -> None:
        cards = [
            ("B000000001", False, "A"),
            ("B000000001", False, "A"),
            ("B000000002", False, "B"),
        ]

        assert [c["rank"] for c in organic_ranks(cards)] == [1, 2]
        assert [c["asin"] for c in organic_ranks(cards)] == ["B000000001", "B000000002"]

    def test_ASINが空のカードは飛ばす(self) -> None:
        cards = [("", False, ""), ("B000000001", False, "A")]

        assert organic_ranks(cards) == [{"rank": 1, "asin": "B000000001", "title": "A"}]

    def test_件数の上限で切る(self) -> None:
        cards = [(f"B00000000{i}", False, f"商品{i}") for i in range(1, 6)]

        assert len(organic_ranks(cards, limit=3)) == 3


def test_自社商品に売れ筋リンクがない場合は同一カテゴリの競合から辿る() -> None:
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from src.infrastructure.rival_scraper import RivalScraper

    page = MagicMock()
    page.locator.return_value.first.count = AsyncMock(return_value=1)
    page.locator.return_value.first.get_attribute = AsyncMock(
        return_value="/gp/bestsellers/toys/123/ref=pd_zg_hrsr"
    )
    ranking = [{"rank": 3, "asin": "B000000003", "title": "別規格を含む商品（バター×1）"}]
    page.evaluate = AsyncMock(return_value=ranking)
    scraper = RivalScraper()
    visit = AsyncMock()
    scraper._goto = visit
    url, items = asyncio.run(scraper._read_ranking(page, None, "B000000001", 12))
    assert url == "https://www.amazon.co.jp/gp/bestsellers/toys/123"
    assert items == ranking
    assert [call.args[1] for call in visit.call_args_list] == [product_url("B000000001"), url]


def test_対象の売れ筋を取得できたら別の商品は開かない() -> None:
    import asyncio
    from unittest.mock import AsyncMock, MagicMock

    from src.infrastructure.rival_scraper import RivalScraper

    page = MagicMock()
    page.evaluate = AsyncMock(return_value=[{"rank": 1}, {"rank": 2}])
    scraper = RivalScraper()
    visit = AsyncMock()
    scraper._goto = visit
    url = "https://www.amazon.co.jp/gp/bestsellers/toys/123"
    assert asyncio.run(scraper._read_ranking(page, url, "B000000001", 1)) == (url, [{"rank": 1}])
    visit.assert_awaited_once_with(page, url)


def test_広告の未掲載ASINでも売れ筋の確認元と商品規格が残る(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    import argparse
    from unittest.mock import AsyncMock, patch
    from rival_research import run_collect

    result = {
        "関連": [], "検索": [], "ランキング": [
            {"asin": "B000000003", "rank": 3, "title": "玩具" * 32 + "（バター×1）"}
        ], "ranking_url": "https://www.amazon.co.jp/gp/bestsellers/toys/123",
    }
    args = argparse.Namespace(
        asin="B000000001", keyword="スクイーズ", ranking_asin="B000000002",
        depth=12, headed=False, out=str(tmp_path / "result.json"),
    )
    with patch("rival_research.load_repository") as repo, patch(
        "src.infrastructure.rival_scraper.RivalScraper.collect", new_callable=AsyncMock,
        return_value=result,
    ) as collect:
        assert run_collect(args) == 0
        repo.assert_not_called()
        collect.assert_awaited_once_with("B000000001", "スクイーズ", limit=12, ranking_asin="B000000002")
    output = capsys.readouterr().out
    assert "（バター×1）" in output and result["ranking_url"] in output
    assert "https://www.amazon.co.jp/dp/B000000003" in output
