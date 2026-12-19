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
        return [[], [], [], ['', '', self.notes.get('C4', '既存ノート')]]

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
        return [row.copy() for row in self.values]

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


def test_空欄のないタブや重複だけのタブを再読しない(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    import json
    from unittest.mock import Mock
    args = cli.arguments(['--cache', str(tmp_path / 'cache.json')])
    args.cache.write_text(json.dumps({f'JP:{args.month}': {'volumes': {'耳かき': 1231}, 'queried': ['耳かき']}}))
    repository = Repository(sheet([['B000000001', '耳かき', '']]))
    repository.read_all_values = Mock(return_value={
        '優先': repository.values,
        '未入力なし': sheet([['B000000003', '耳かき', '8']]),
        '重複': sheet([['B000000002', '綿棒', ''], ['B000000002', '別', '']]),
    })
    reads = Mock(wraps=repository.read_values)
    monkeypatch.setattr(repository, "read_values", reads)
    monkeypatch.setattr(cli, "build_repository", lambda: repository)
    monkeypatch.setattr(cli, "async_playwright", lambda: pytest.fail("重複行を再照会した"))
    asyncio.run(cli.run(args))
    assert reads.call_count == 2
    assert all(c.args == ('優先',) for c in reads.call_args_list)


def test_サインイン画面への戻りを認証成功と扱わない(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from unittest.mock import AsyncMock, Mock
    from src.infrastructure import sellersprite_login as auth

    monkeypatch.setattr(auth, 'read_credentials', lambda _: ('account', 'secret-value'))
    page = Mock(url='https://www.sellersprite.com/w/user/signin?code=private-data')
    page.goto = AsyncMock()
    page.wait_for_url = AsyncMock()
    page.locator.return_value = AsyncMock()
    with pytest.raises(RuntimeError, match='ログイン画面') as error:
        asyncio.run(auth.login(page, tmp_path))
    assert 'secret-value' not in str(error.value)
    assert 'private-data' not in str(error.value)


@pytest.mark.parametrize('path', ['/w/user/signup', '/jp/w/user/login', '/w/user/signin'])
def test_登録画面へのリダイレクトでは検索数を未収録扱いしない(path: str) -> None:
    from unittest.mock import AsyncMock
    page = AsyncMock()
    page.evaluate.return_value = {'status':200, 'path':path, 'payload':None}
    client = cli.SellerSpriteVolumeClient(page, '2026.11')
    with pytest.raises(RuntimeError, match='認証'):
        asyncio.run(client.fetch(['耳かき']))


def test_認証以外のHTMLは応答本文を出さずに失敗させる() -> None:
    from unittest.mock import AsyncMock
    page = AsyncMock()
    page.evaluate.return_value = {'status':200, 'path':'/service', 'payload':None}
    with pytest.raises(RuntimeError, match='JSON'):
        asyncio.run(cli.SellerSpriteVolumeClient(page, '2026.11').fetch(['耳かき']))


def test_欠けた応答を未収録扱いしない() -> None:
    from unittest.mock import AsyncMock
    page = AsyncMock()
    page.evaluate.return_value = {'status':200, 'payload':{'code':'OK','data':{}}}
    with pytest.raises(ValueError, match='検索結果'):
        asyncio.run(cli.SellerSpriteVolumeClient(page, '2026.11').fetch(['未収録']))


@pytest.mark.parametrize('alteration', ['keyword', 'note', 'asin'])
def test_反映直後の変更を検知する(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, alteration: str
) -> None:
    import json

    args = cli.arguments(['--cache', str(tmp_path / 'cache.json')])
    args.cache.write_text(json.dumps({f'JP:{args.month}': {'volumes': {'確認': 1}, 'queried': ['確認']}}))
    repository = Repository(sheet([['B000000001', '確認', '']]))
    monkeypatch.setattr(cli, 'build_repository', lambda: repository)

    def update(notes: dict[str, str]) -> None:
        if alteration != 'note':
            repository.worksheet_instance.notes.update(notes)
            repository.values[3][int(alteration == 'keyword')] = 'changed'

    monkeypatch.setattr(repository.worksheet_instance, 'update_notes', update)
    with pytest.raises(RuntimeError, match='検証'):
        asyncio.run(cli.run(args))


def _login_file(tmp_path: Path) -> Path:
    import json
    tmp_path.chmod(0o700)
    path = tmp_path / 'credentials.json'
    path.write_text(json.dumps({'email': 'account@example.invalid', 'password': 'example', 'other': 1}))
    path.chmod(0o600)
    return path


def _login_page(rejected: bool) -> object:
    from unittest.mock import AsyncMock, Mock
    page = Mock(url='https://www.sellersprite.com/w/user/signin' if rejected else 'https://www.sellersprite.com/v2/me')
    page.goto = AsyncMock()
    page.wait_for_url = AsyncMock()
    field = AsyncMock()
    field.inner_text.return_value = 'パスワードエラー、連続するとロックします' if rejected else 'メールアドレス\naccount@example.invalid'
    field.evaluate_all.return_value = []
    field.count.return_value = 0 if rejected else 1
    page.locator.return_value = field
    return page


def test_拒否された保存情報は再送せずファイル更新で再開する(tmp_path: Path) -> None:
    from src.infrastructure import sellersprite_login as auth
    path = _login_file(tmp_path)
    page = _login_page(True)
    with pytest.raises(RuntimeError, match='パスワード') as result:
        asyncio.run(auth.login(page, path))
    assert 'example' not in str(result.value)
    other = _login_page(False)
    with pytest.raises(RuntimeError, match='再送'):
        asyncio.run(auth.login(other, path))
    other.goto.assert_not_called()
    assert all('example' not in p.read_text() for p in tmp_path.iterdir() if p != path)
    newer = tmp_path / 'new'
    newer.write_text(path.read_text().replace('"example"', '"changed"'))
    newer.chmod(0o600)
    newer.replace(path)
    asyncio.run(auth.login(other, path))
    other.goto.assert_awaited_once()


def test_ログイン画面への遷移だけではパスワード拒否と決めない(tmp_path: Path) -> None:
    from src.infrastructure import sellersprite_login as auth
    path = _login_file(tmp_path)
    page = _login_page(True)
    page.locator.return_value.inner_text.return_value = '確認コードを入力してください'
    with pytest.raises(RuntimeError, match='ログイン画面'):
        asyncio.run(auth.login(page, path))
    asyncio.run(auth.login(_login_page(False), path))


def test_ローカルでの認証成功時だけ安全に更新する(tmp_path: Path) -> None:
    import json
    from src.infrastructure import sellersprite_login as auth
    path = _login_file(tmp_path)
    original = path.read_bytes()
    with pytest.raises(RuntimeError):
        asyncio.run(auth.update_password(_login_page(True), path, 'not-accepted'))
    assert path.read_bytes() == original
    unknown = _login_page(False)
    unknown.url = 'https://www.sellersprite.com/jp/'
    unknown.locator.return_value.count.return_value = 1
    with pytest.raises(RuntimeError):
        asyncio.run(auth.update_password(unknown, path, 'unconfirmed'))
    assert path.read_bytes() == original
    asyncio.run(auth.update_password(_login_page(False), path, 'changed'))
    assert path.stat().st_mode & 0o777 == 0o600
    assert json.loads(path.read_text()) == {**json.loads(original), 'password': 'changed'}
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize('account', ['', 'other@example.invalid', 'otheraccount@example.invalid'])
def test_別アカウントや未認証画面では保存しない(tmp_path: Path, account: str) -> None:
    from src.infrastructure import sellersprite_login as auth
    path = _login_file(tmp_path)
    page = _login_page(False)
    page.locator.return_value.inner_text.return_value = account
    original = path.read_bytes()
    with pytest.raises(RuntimeError):
        asyncio.run(auth.update_password(page, path, 'unconfirmed'))
    assert path.read_bytes() == original


def test_パスワード入力は端末上でのみ許可しシートを開かない(monkeypatch: pytest.MonkeyPatch) -> None:
    args = cli.arguments(['--set-password'])
    monkeypatch.setattr(cli.sys.stdin, 'isatty', lambda: False)
    monkeypatch.setattr(cli, 'build_repository', lambda: pytest.fail('認証だけのため開かない'))
    monkeypatch.setattr(cli, 'async_playwright', lambda: pytest.fail('端末で入力できる場合のみ起動する'))
    with pytest.raises(RuntimeError, match='ターミナル'):
        asyncio.run(cli.run(args))
    with pytest.raises(SystemExit):
        cli.arguments(['--set-password', '--dry-run'])


def test_新規認証が拒否されても照会済みの行を反映し失敗を通知する(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import json
    from unittest.mock import AsyncMock
    from src.infrastructure.sellersprite_login import PasswordRejected
    args = cli.arguments(['--cache', str(tmp_path / 'cache.json')])
    args.cache.write_text(json.dumps({f'JP:{args.month}': {'volumes': {'耳かき': 1231}, 'queried': ['耳かき']}}))
    repo = Repository(sheet([['B000000001', '耳かき', ''], ['B000000002', '耳かき\n綿棒', '']]))
    monkeypatch.setattr(cli, 'build_repository', lambda: repo)
    monkeypatch.setattr(cli, 'fetch_pending', AsyncMock(side_effect=PasswordRejected('拒否')))
    with pytest.raises(PasswordRejected):
        asyncio.run(cli.run(args))
    assert repo.values[3][2] == '1231'
    assert repo.values[4][2] == ''


def test_入力を非表示にできない端末では入力前に中断する(monkeypatch: pytest.MonkeyPatch) -> None:
    import getpass
    import warnings

    def no_echo_control(prompt: str) -> str:
        warnings.warn('No echo control', getpass.GetPassWarning)
        pytest.fail('非表示にできないまま入力を続行した')

    monkeypatch.setattr(cli.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(cli.getpass, 'getpass', no_echo_control)
    with pytest.raises(getpass.GetPassWarning):
        asyncio.run(cli.run(cli.arguments(['--set-password'])))
