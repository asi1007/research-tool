from src.domain.value_objects.supplier_skips import SupplierSkips
from src.usecases.find_supplier_auto import (
    EMPTY_ATTEMPTS,
    EMPTY_CANDIDATES_REASON,
    collect_until_candidates,
    SKIP_PREFIX,
    build_decision_prompt,
    parse_decision,
    looks_blocked,
    parse_skips,
    pick_batch,
    skip_reason_for,
)
from src.usecases.select_supplier_targets import SupplierTarget


def _target(asin: str, row: int = 4) -> SupplierTarget:
    return SupplierTarget(row_number=row, asin=asin, title=f"商品{asin}", image_url=f"https://img/{asin}.jpg")


class TestPickBatch:
    def test_価格帯をまたいで1件ずつ取る(self) -> None:
        by_sheet = {
            "自動調査500円以下": [_target("B000000001"), _target("B000000002")],
            "自動調査500円-700円": [_target("B000000003")],
            "自動調査700円-1000円": [_target("B000000004"), _target("B000000005")],
        }

        batch = pick_batch(by_sheet, SupplierSkips(), limit=5)

        assert [asin.asin for _, asin in batch] == [
            "B000000001", "B000000003", "B000000004", "B000000002", "B000000005",
        ]

    def test_対象が尽きたタブは飛ばす(self) -> None:
        by_sheet = {"自動調査500円以下": [], "自動調査500円-700円": [_target("B000000001")]}

        batch = pick_batch(by_sheet, SupplierSkips(), limit=5)

        assert batch == [("自動調査500円-700円", by_sheet["自動調査500円-700円"][0])]

    def test_件数の上限で切る(self) -> None:
        by_sheet = {"A": [_target(f"B00000000{i}") for i in range(1, 6)]}

        assert len(pick_batch(by_sheet, SupplierSkips(), limit=2)) == 2

    def test_飛ばすと決めたASINは取らない(self) -> None:
        skips = SupplierSkips({"B000000001": "画像検索で外れた"})
        by_sheet = {"A": [_target("B000000001"), _target("B000000002")]}

        assert [t.asin for _, t in pick_batch(by_sheet, skips, limit=5)] == ["B000000002"]

    def test_ASINが読めない行は取らない(self) -> None:
        by_sheet = {"A": [_target("メモ"), _target("B000000002")]}

        assert [t.asin for _, t in pick_batch(by_sheet, SupplierSkips(), limit=5)] == ["B000000002"]

    def test_対象が無ければ空(self) -> None:
        assert pick_batch({"A": []}, SupplierSkips(), limit=5) == []


class TestParseSkips:
    def test_飛ばした行を理由つきで拾う(self) -> None:
        text = f"書き込み2件\n{SKIP_PREFIX} B000000001 画像検索で別カテゴリが返った\n{SKIP_PREFIX} B000000002 1688に同款なし"

        assert parse_skips(text) == {"B000000001": "画像検索で別カテゴリが返った", "B000000002": "1688に同款なし"}

    def test_理由が無くても拾う(self) -> None:
        assert parse_skips(f"{SKIP_PREFIX} B000000001") == {"B000000001": ""}

    def test_ASINでない行は無視する(self) -> None:
        assert parse_skips(f"{SKIP_PREFIX} これはASINではない") == {}


class TestSupplierSkips:
    def test_追加して読み戻せる(self, tmp_path) -> None:
        path = tmp_path / "skips.json"
        skips = SupplierSkips.load(path)
        skips.add("B000000001", "画像検索で外れた")
        skips.save(path)

        assert SupplierSkips.load(path).contains("B000000001") is True

    def test_ファイルが無ければ空(self, tmp_path) -> None:
        assert SupplierSkips.load(tmp_path / "missing.json").contains("B000000001") is False


class FakeRepository:
    def __init__(self, values: dict[str, list[list]]) -> None:
        self.values = values
        self.batches: list[list[str]] = []

    def read_sheets(self, titles: list[str]) -> dict[str, list[list]]:
        self.batches.append(titles)
        return {name: self.values[name] for name in titles}

    def sheet_titles(self) -> list[str]:
        return list(self.values)

    def read_values(self, sheet_name: str) -> list[list]:
        return self.values[sheet_name]


CODE_ROW = ["んh", "CHECK2", "ASIN_SELL", "IMAGE", "TITLE_SELL", "LINK_LOWEST"]
LABEL_ROW = ["", "", "ASIN", "画像", "商品名", "購入先"]
UNIT_ROW = ["", "", "", "", "", ""]


def _sheet(rows: list[list]) -> list[list]:
    return [CODE_ROW, LABEL_ROW, UNIT_ROW, *rows]


SCRAPED = {
    "candidates": [
        {
            "offer_id": "123456789012",
            "title": "汽车挡风玻璃擦清洁刷",
            "company": "義烏の会社",
            "province": "浙江",
            "card_price": 7.6,
            "variants": [{"spec": "1套+4个布套", "price": 9.46}, {"spec": "1套+1个布套", "price": 7.07}],
        }
    ]
}


class TestRun:
    def _args(self, **overrides):
        import argparse

        base = {"limit": 5, "interval": 0, "sheet": None, "timeout": 60, "variant_offers": 2, "dry_run": False, "debug": False}
        base.update(overrides)
        return argparse.Namespace(**base)

    def test_対象が無ければclaudeを起動しない(self, monkeypatch) -> None:
        import find_supplier_auto as cli

        called = {"run": False}
        monkeypatch.setattr(cli, "run_claude", lambda *a, **k: called.update(run=True) or (0, ""))
        repository = FakeRepository({"自動調査1000円以下": _sheet([["", "", "B000000001", "=IMAGE(\"x\")", "商品", "https://detail.1688.com/offer/1.html"]])})

        assert cli.run(self._args(), repository=repository) == 0
        assert called["run"] is False

    def test_キャプチャが出たら2を返す(self, monkeypatch, tmp_path) -> None:
        import find_supplier_auto as cli
        from src.infrastructure.alibaba_scraper import CaptchaError

        def 止まる(*args, **kwargs):
            raise CaptchaError("1688 がキャプチャを出しました")

        monkeypatch.setattr(cli, "SKIPS_PATH", tmp_path / "skips.json")
        monkeypatch.setattr(cli, "download_image", lambda target, directory: tmp_path / "x.jpg")
        monkeypatch.setattr(cli, "collect", 止まる)
        repository = FakeRepository({"自動調査1000円以下": _sheet([["", "", "B000000001", '=HYPERLINK("u", IMAGE("https://img/1.jpg"))', "商品", ""]])})

        assert cli.run(self._args(), repository=repository) == 2

    def test_飛ばしたASINを記録して次回は選ばない(self, monkeypatch, tmp_path) -> None:
        import find_supplier_auto as cli
        from src.domain.value_objects.supplier_skips import SupplierSkips

        path = tmp_path / "skips.json"
        monkeypatch.setattr(cli, "SKIPS_PATH", path)
        monkeypatch.setattr(cli, "download_image", lambda target, directory: tmp_path / "x.jpg")
        monkeypatch.setattr(cli, "collect", lambda image_path, variant_offers=2: SCRAPED)
        monkeypatch.setattr(cli, "run_claude", lambda *a, **k: (0, f"{SKIP_PREFIX} B000000001 別カテゴリが返った"))
        repository = FakeRepository({"自動調査1000円以下": _sheet([["", "", "B000000001", '=HYPERLINK("u", IMAGE("https://img/1.jpg"))', "商品", ""]])})

        assert cli.run(self._args(), repository=repository) == 0
        assert SupplierSkips.load(path).contains("B000000001") is True

    def test_全件が空なら飛ばす記録を残さず3を返す(self, monkeypatch, tmp_path) -> None:
        import find_supplier_auto as cli
        from src.domain.value_objects.supplier_skips import SupplierSkips

        path = tmp_path / "skips.json"
        monkeypatch.setattr(cli, "SKIPS_PATH", path)
        monkeypatch.setattr(cli, "download_image", lambda target, directory: tmp_path / "x.jpg")
        monkeypatch.setattr(cli, "collect", lambda image_path, variant_offers=2: {"candidates": []})
        repository = FakeRepository({"自動調査1000円以下": _sheet([["", "", "B000000001", '=HYPERLINK("u", IMAGE("https://img/1.jpg"))', "商品", ""]])})

        assert cli.run(self._args(), repository=repository) == 3
        assert SupplierSkips.load(path).contains("B000000001") is False

    def test_claudeが失敗したら飛ばす記録に残さない(self, monkeypatch, tmp_path) -> None:
        import find_supplier_auto as cli
        from src.domain.value_objects.supplier_skips import SupplierSkips

        path = tmp_path / "skips.json"
        monkeypatch.setattr(cli, "SKIPS_PATH", path)
        monkeypatch.setattr(cli, "download_image", lambda target, directory: tmp_path / "x.jpg")
        monkeypatch.setattr(cli, "collect", lambda image_path, variant_offers=2: SCRAPED)
        monkeypatch.setattr(cli, "run_claude", lambda *a, **k: (1, "claude を起動できません"))
        repository = FakeRepository({"自動調査1000円以下": _sheet([["", "", "B000000001", '=HYPERLINK("u", IMAGE("https://img/1.jpg"))', "商品", ""]])})

        assert cli.run(self._args(), repository=repository) == 0
        assert SupplierSkips.load(path).contains("B000000001") is False

    def test_選ばれた候補を書き込む(self, monkeypatch, tmp_path) -> None:
        import find_supplier_auto as cli

        written: dict = {}
        monkeypatch.setattr(cli, "SKIPS_PATH", tmp_path / "skips.json")
        monkeypatch.setattr(cli, "download_image", lambda target, directory: tmp_path / "x.jpg")
        monkeypatch.setattr(cli, "collect", lambda image_path, variant_offers=2: SCRAPED)
        monkeypatch.setattr(
            cli,
            "run_claude",
            lambda *a, **k: (0, '[{"offerId": "123456789012", "spec": "1套+4个布套", "price": 9.46, "quantity": 1}]'),
        )
        monkeypatch.setattr(
            cli,
            "write_candidates",
            lambda sheet, target, decided, repository: written.update(asin=target.asin, decided=decided) or 4,
        )
        repository = FakeRepository({"自動調査1000円以下": _sheet([["", "", "B000000001", '=HYPERLINK("u", IMAGE("https://img/1.jpg"))', "商品", ""]])})

        assert cli.run(self._args(), repository=repository) == 0
        assert written["asin"] == "B000000001"
        assert written["decided"][0]["offerId"] == "123456789012"


class TestBuildDecisionPrompt:
    def test_Amazon側の商品名と候補の規格を渡す(self) -> None:
        prompt = build_decision_prompt(_target("B000000001"), SCRAPED)

        assert "商品B000000001" in prompt
        assert "123456789012" in prompt
        assert "1套+4个布套" in prompt

    def test_出力の形と飛ばし方を指示する(self) -> None:
        prompt = build_decision_prompt(_target("B000000001"), SCRAPED)

        assert "offerId" in prompt and "quantity" in prompt
        assert SKIP_PREFIX in prompt

    def test_ブランド品と生き物は書かずに飛ばすと指示する(self) -> None:
        prompt = build_decision_prompt(_target("B000000001"), SCRAPED)
        assert "ブランド品" in prompt
        assert "生き物" in prompt

    def test_ブラウザを使わないと明記する(self) -> None:
        # 候補は playwright が取り終えている。claude はもう検索しない
        assert "ブラウザ" in build_decision_prompt(_target("B000000001"), SCRAPED)


class TestSkipReasonFor:
    def test_候補が空なら理由を返す(self) -> None:
        assert skip_reason_for({"candidates": []}) == EMPTY_CANDIDATES_REASON

    def test_候補があればNone(self) -> None:
        assert skip_reason_for(SCRAPED) is None


class TestLooksBlocked:
    def test_候補が1件も出ない実行は遮断として扱う(self) -> None:
        assert looks_blocked(empty_count=3, found_count=0) is True

    def test_他の行で候補が出ていれば同款が無いだけ(self) -> None:
        assert looks_blocked(empty_count=2, found_count=1) is False

    def test_空が無ければ遮断でない(self) -> None:
        assert looks_blocked(empty_count=0, found_count=0) is False


class TestParseDecision:
    def test_候補のJSONを取り出す(self) -> None:
        text = 'この候補が一致します\n```json\n[{"offerId": "123456789012", "spec": "1套+4个布套", "price": 9.46, "quantity": 1}]\n```'

        candidates, skip = parse_decision(text)

        assert skip is None
        assert candidates[0]["offerId"] == "123456789012"

    def test_飛ばす指示を取り出す(self) -> None:
        candidates, skip = parse_decision(f"{SKIP_PREFIX} B000000001 別カテゴリしか返っていない")

        assert candidates == []
        assert skip == "別カテゴリしか返っていない"

    def test_どちらも無ければ飛ばす扱い(self) -> None:
        candidates, skip = parse_decision("判断できませんでした")

        assert candidates == []
        assert skip is not None


class TestCollectUntilCandidates:
    def test_候補が出たらその場で返す(self) -> None:
        calls = []

        def collect() -> dict:
            calls.append(1)
            return {"candidates": [{"offer_id": "1"}]}

        assert collect_until_candidates(collect)["candidates"] == [{"offer_id": "1"}]
        assert len(calls) == 1

    def test_0件なら引き直す(self) -> None:
        results = [{"candidates": []}, {"candidates": [{"offer_id": "1"}]}]

        collected = collect_until_candidates(lambda: results.pop(0))

        assert collected["candidates"] == [{"offer_id": "1"}]

    def test_既定の回数で打ち切る(self) -> None:
        calls = []

        def collect() -> dict:
            calls.append(1)
            return {"candidates": []}

        assert collect_until_candidates(collect)["candidates"] == []
        assert len(calls) == EMPTY_ATTEMPTS

    def test_引き直す前に間を空けさせる(self) -> None:
        waits = []

        collect_until_candidates(lambda: {"candidates": []}, on_retry=waits.append)

        assert waits == list(range(1, EMPTY_ATTEMPTS))


import pytest


@pytest.mark.parametrize('stage', ['captcha', 'download', 'decision', 'write'])
def test_商品単位のエラーでも次の商品を書き込む(monkeypatch, tmp_path, stage: str) -> None:
    import find_supplier_auto as cli

    monkeypatch.setattr(cli, 'SKIPS_PATH', tmp_path / 'skips.json')
    targets = [_target('B000000001'), _target('B000000002')]
    monkeypatch.setattr(cli, 'collect_targets', lambda *args: {'自動調査1000円以下': targets})
    visited: list[str] = []
    written: list[str] = []

    def download(target, directory):
        visited.append(target.asin)
        if stage == 'download' and len(visited) == 1:
            raise RuntimeError('image failure')
        return tmp_path / 'image.jpg'

    def collect(*args, **kwargs):
        if stage == 'captcha' and len(visited) == 1:
            raise cli.CaptchaError('captcha')
        return SCRAPED

    def decision(*args):
        if stage == 'decision' and len(visited) == 1:
            raise ValueError('invalid candidate')
        return (0, '[{"offerId":"123456789012","price":1,"quantity":1,"spec":"白"}]')

    def write(sheet, target, decided, repository):
        if stage == 'write' and len(visited) == 1:
            raise RuntimeError('write failure')
        written.append(target.asin)
        return 1

    monkeypatch.setattr(cli, 'download_image', download)
    monkeypatch.setattr(cli, 'collect', collect)
    monkeypatch.setattr(cli, 'run_claude', decision)
    monkeypatch.setattr(cli, 'write_candidates', write)
    result = cli.run(TestRun()._args(), repository=FakeRepository({}))

    assert visited == ['B000000001', 'B000000002']
    assert written == ['B000000002']
    assert result == (2 if stage == 'captcha' else 1)
    assert not SupplierSkips.load(tmp_path / 'skips.json').contains('B000000001')


def test_仕入先候補の抽出では価格帯だけを一括取得する() -> None:
    import find_supplier_auto as cli

    repository = FakeRepository({"自動調査2000円以上": _sheet([]), "候補外": [], "自動調査500円以下": _sheet([])})
    targets = cli.collect_targets(cli.parse_args([]), repository, SupplierSkips())
    assert list(targets) == ["自動調査500円以下", "自動調査2000円以上"]
    assert repository.batches == [list(targets)]
