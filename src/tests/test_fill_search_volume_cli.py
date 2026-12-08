from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

import pytest

import fill_search_volume as cli
from src.tests.test_search_volume import sheet


def test_引数なしで前月と保存済み認証情報を使う() -> None:
    args = cli.arguments([])
    expected = date.today().replace(day=1).toordinal() - 1
    assert args.month == date.fromordinal(expected).strftime('%Y.%m')
    assert args.session is None
    assert args.credentials == Path.home() / '.config/sellersprite/credentials.json'


def test_不正な月は実行前に拒否する() -> None:
    with pytest.raises(SystemExit):
        cli.arguments(['--month', '2026.13'])


class Worksheet:
    def __init__(self) -> None:
        self.notes: dict[str, str] = {}

    def get_notes(self) -> list[list[str]]:
        return [[], [], [], ['', '', '既存ノート']]

    def update_notes(self, notes: dict[str, str]) -> None:
        self.notes.update(notes)


class Repository:
    def __init__(self, values: list[list]) -> None:
        self.values = values
        self.spreadsheet = self
        self.worksheet_instance = Worksheet()

    def worksheet(self, title: str) -> Worksheet:
        return self.worksheet_instance

    def read_all_values(self) -> dict[str, list[list]]:
        return {'優先': self.values}

    def read_values(self, title: str) -> list[list]:
        return self.values

    def apply_updates(self, title: str, updates: dict[int, dict[int, object]]) -> None:
        for row, cells in updates.items():
            for column, value in cells.items():
                self.values[row - 1][column] = value


def test_月別キャッシュがあれば認証なしで空欄だけ補完する(monkeypatch, tmp_path) -> None:
    import json

    args = cli.arguments(['--cache', str(tmp_path / 'cache.json'), '--month', '2026.10'])
    args.cache.write_text(json.dumps({'JP:2026.10': {'volumes': {'耳かき': 1231}, 'queried': ['耳かき']}}))
    repository = Repository(sheet([['B000000001', '耳かき', ''], ['B000000002', '耳かき', '500']]))
    monkeypatch.setattr(cli, 'build_repository', lambda: repository)
    monkeypatch.setattr(cli, 'async_playwright', lambda: pytest.fail('キャッシュ補完にブラウザは不要'))
    asyncio.run(cli.run(args))
    assert repository.values[3][2] == '1231'
    assert repository.values[4][2] == '500'
    assert '既存ノート' in repository.worksheet_instance.notes['C4']
    assert '2026.10' in repository.worksheet_instance.notes['C4']


def test_対象がなければ認証もブラウザ起動もしない(monkeypatch, tmp_path) -> None:
    args = cli.arguments(['--cache', str(tmp_path / 'cache.json')])
    monkeypatch.setattr(cli, 'build_repository', lambda: Repository(sheet([['B000000001', '耳かき', '500']])))
    monkeypatch.setattr(cli, 'async_playwright', lambda: pytest.fail('対象なし'))
    asyncio.run(cli.run(args))


def test_認証情報の権限と必須キーを検証する(tmp_path) -> None:
    import json
    from src.infrastructure.sellersprite_login import read_credentials

    tmp_path.chmod(0o700)
    credentials = tmp_path / 'credentials.json'
    credentials.write_text(json.dumps({'email': 'test@example.com', 'password': 'test-password'}))
    credentials.chmod(0o644)
    with pytest.raises(ValueError, match='権限'):
        read_credentials(credentials)
    credentials.chmod(0o600)
    assert read_credentials(credentials) == ('test@example.com', 'test-password')
    credentials.write_text('{}')
    with pytest.raises(ValueError, match='emailとpassword'):
        read_credentials(credentials)
