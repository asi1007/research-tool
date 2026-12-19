from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from src.infrastructure import sellersprite_chrome as chrome
from src.infrastructure import sellersprite_login as auth


@pytest.fixture
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    tmp_path.chmod(0o700)
    path = tmp_path / 'credentials.json'
    path.write_text(json.dumps({'email': 'member@example.invalid', 'password': 'rejected'}))
    path.chmod(0o600)
    monkeypatch.setattr(chrome, 'DEFAULT_CREDENTIALS', path)
    path.with_name('chrome-session.enabled').touch(mode=0o600)
    return path


def _cookie(domain: str = '.sellersprite.com') -> dict:
    return {'domain': domain, 'name': 'session', 'value': 'test-only', 'path': '/', 'secure': True}


def _result(cookies: list[dict]) -> dict:
    return {'content': [{'type': 'text', 'text': f'### Result\n{json.dumps(cookies)}\n### Ran Playwright code\n...'}]}


def test_scoped_state_has_only_sellersprite_domains() -> None:
    assert chrome.session_cookies(_result([_cookie()])) == [_cookie()]
    assert chrome.session_cookies(_result([_cookie('www.sellersprite.com')])) == [_cookie('www.sellersprite.com')]
    for bad in ['.example.invalid', 'sellersprite.com.example.invalid', 'othersellersprite.com', '.com']:
        with pytest.raises(auth.LoginFailed) as err:
            chrome.session_cookies(_result([_cookie(), _cookie(bad)]))
        assert 'test-only' not in str(err.value)


@pytest.mark.parametrize('result', [
    _result([]), {'content': []}, {'isError': True, **_result([_cookie()])},
    {'content': [{'type': 'text', 'text': '### Result\n[not-json-test-only'}]},
])
def test_empty_or_invalid_handoff_fails_without_exposing_values(result: dict) -> None:
    with pytest.raises(auth.LoginFailed) as exc:
        chrome.session_cookies(result)
    assert 'test-only' not in str(exc.value)


def test_password_success_never_touches_chrome(config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page = AsyncMock()
    signin = AsyncMock()
    monkeypatch.setattr(chrome, 'login', signin)
    monkeypatch.setattr(chrome, 'chrome_cookies', AsyncMock(side_effect=AssertionError))
    asyncio.run(chrome.authenticate(page, config))
    signin.assert_awaited_once_with(page, config)


def test_known_bad_password_borrows_session_and_checks_account(config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page = Mock(context=AsyncMock())
    auth.record_rejection(config, auth._revision(config))
    handoff = AsyncMock(return_value=[_cookie()])
    verify = AsyncMock(return_value=True)
    monkeypatch.setattr(chrome, 'chrome_cookies', handoff)
    monkeypatch.setattr(chrome, 'matches_account', verify)
    asyncio.run(chrome.authenticate(page, config))
    page.goto.assert_not_called()
    handoff.assert_awaited_once()
    page.context.clear_cookies.assert_awaited_once()
    page.context.add_cookies.assert_awaited_once_with([_cookie()])
    verify.assert_awaited_once_with(page, 'member@example.invalid')
    assert auth._rejection(config).exists()


@pytest.mark.parametrize('custom_path', [True, False])
def test_no_opt_in_or_custom_account_does_not_use_extension(
    config: Path, monkeypatch: pytest.MonkeyPatch, custom_path: bool,
) -> None:
    if custom_path:
        monkeypatch.setattr(chrome, 'DEFAULT_CREDENTIALS', config.with_name('another.json'))
    else:
        config.with_name('chrome-session.enabled').unlink()
    auth.record_rejection(config, auth._revision(config))
    monkeypatch.setattr(chrome, 'chrome_cookies', AsyncMock(side_effect=AssertionError))
    with pytest.raises(auth.PasswordRejected):
        asyncio.run(chrome.authenticate(Mock(), config))


def test_wrong_account_and_expired_session_are_rejected(config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    page = Mock(context=AsyncMock())
    monkeypatch.setattr(chrome, 'login', AsyncMock(side_effect=auth.LoginFailed('ログイン不可')))
    monkeypatch.setattr(chrome, 'chrome_cookies', AsyncMock(return_value=[_cookie()]))
    monkeypatch.setattr(chrome, 'matches_account', AsyncMock(return_value=False))
    with pytest.raises(auth.LoginFailed, match='アカウント'):
        asyncio.run(chrome.authenticate(page, config))
    assert page.context.clear_cookies.await_count == 2


def test_untrusted_config_is_not_executed(tmp_path: Path) -> None:
    path = tmp_path / 'config.toml'
    template = ('[mcp_servers.playwright]\ncommand="npx"\n'
                'args=["-y","@playwright/mcp@0.0.83","--extension"]\n'
                '[mcp_servers.playwright.env]\nPLAYWRIGHT_MCP_EXTENSION_TOKEN="demo"\n')
    path.write_text(template)
    package, token = chrome.extension_settings(path)
    assert package == '@playwright/mcp@0.0.83' and token == 'demo'
    for invalid in [template.replace('npx', 'other'), template.replace('@playwright/mcp', 'unknown'),
                    template.replace('--extension', '--headless'), template.replace('demo', '')]:
        path.write_text(invalid)
        with pytest.raises(auth.LoginFailed):
            chrome.extension_settings(path)


def test_extension_reply_is_scoped_and_not_forwarded_to_logs(caplog: pytest.LogCaptureFixture) -> None:
    process = Mock()
    process.stdin.drain = AsyncMock()
    process.stdout.readline = AsyncMock(side_effect=[
        b'{"jsonrpc":"2.0","id":1,"result":{}}\n',
        b'{"jsonrpc":"2.0","method":"notifications/tools/list_changed"}\n',
        json.dumps({'id': 2, 'result': _result([_cookie()])}).encode(),
    ])
    assert asyncio.run(chrome._exchange(process)) == [_cookie()]
    req = json.loads(process.stdin.write.call_args.args[0])['params']
    code = req['arguments']['code']
    assert auth.PROFILE_URL in code and auth.MINER_URL in code
    assert 'storageState' not in code and 'page.goto' not in code
    assert 'test-only' not in caplog.text


def test_bridge_failure_is_sanitized_and_process_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chrome, 'extension_settings', lambda path: ('@playwright/mcp@0.0.83', 'fake-secret'))
    child = Mock(returncode=1)
    child.stderr.read = AsyncMock(return_value=b'fake-secret')
    child.wait = AsyncMock(return_value=1)
    spawn = AsyncMock(return_value=child)
    monkeypatch.setattr(chrome.asyncio, 'create_subprocess_exec', spawn)
    monkeypatch.setattr(chrome, '_exchange', AsyncMock(side_effect=RuntimeError('fake-secret')))
    with pytest.raises(auth.LoginFailed) as error:
        asyncio.run(chrome.chrome_cookies())
    assert 'fake-secret' not in str(error.value)
    child.stdin.close.assert_called_once()
    child.wait.assert_awaited_once()
    assert 'fake-secret' not in str(spawn.call_args.args)
    assert '--offline' in spawn.call_args.args
    assert not Path(spawn.call_args.kwargs['cwd']).exists()


def test_session_file_never_borrows_chrome_and_headless_closes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import fill_search_volume as cli

    session = tmp_path / 'session.json'
    session.write_text('{}')
    session.chmod(0o600)
    args = cli.arguments(['--session', str(session), '--cache', str(tmp_path/'cache.json')])
    playwright = Mock()
    browser = AsyncMock()
    playwright.chromium.launch = AsyncMock(return_value=browser)
    launch = Mock()
    launch.return_value.__aenter__ = AsyncMock(return_value=playwright)
    launch.return_value.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(cli, 'async_playwright', launch)
    monkeypatch.setattr(cli, 'authenticate', AsyncMock(side_effect=AssertionError))
    monkeypatch.setattr(cli.SellerSpriteVolumeClient, 'fetch', AsyncMock(side_effect=RuntimeError('expired')))
    with pytest.raises(RuntimeError, match='expired'):
        asyncio.run(cli.fetch_pending(args, ['テスト'], {}, {}))
    playwright.chromium.launch.assert_awaited_once_with(headless=True)
    browser.new_context.assert_awaited_once_with(storage_state=str(session))
    browser.close.assert_awaited_once()


@pytest.mark.parametrize('expired', [{'status': 401}, {'status': 200, 'path': '/jp/w/user/login'}])
@pytest.mark.parametrize('recovers', [True, False])
def test_検索中の認証切れは一度だけ再ログインする(
    config: Path, monkeypatch: pytest.MonkeyPatch, expired: dict, recovers: bool,
) -> None:
    import fill_search_volume as cli

    args = cli.arguments(['--credentials', str(config), '--cache', str(config.parent / 'cache.json')])
    browser = AsyncMock()
    page = browser.new_context.return_value.new_page.return_value
    ok = {'status': 200, 'payload': {'code': 'OK', 'data': {'items': [], 'total': 0}}}
    page.evaluate.side_effect = [expired, ok if recovers else expired]
    playwright = Mock()
    playwright.chromium.launch = AsyncMock(return_value=browser)
    launch = Mock()
    launch.return_value.__aenter__ = AsyncMock(return_value=playwright)
    launch.return_value.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(cli, 'async_playwright', launch)
    signin = AsyncMock()
    monkeypatch.setattr(cli, 'authenticate', signin)
    saved = {'volumes': {}, 'queried': []}
    run = cli.fetch_pending(args, ['テスト'], saved, {})
    if recovers:
        asyncio.run(run)
    else:
        with pytest.raises(auth.LoginFailed):
            asyncio.run(run)
    assert saved['queried'] == (['テスト'] if recovers else [])
    assert signin.await_count == 2
    signin.assert_awaited_with(page, config)
    assert page.evaluate.await_args_list[0] == page.evaluate.await_args_list[1]
