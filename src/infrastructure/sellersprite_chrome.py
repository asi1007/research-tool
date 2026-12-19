from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import signal
import sys
import tempfile
from pathlib import Path

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

from playwright.async_api import Page

from src.infrastructure.sellersprite_login import (
    DEFAULT_CREDENTIALS, LoginFailed, MINER_URL, PROFILE_URL, login, matches_account, read_credentials,
)

logger = logging.getLogger(__name__)
CHROME_OPT_IN = 'chrome-session.enabled'
DOMAINS = ('sellersprite.com', 'www.sellersprite.com')
# MCP の標準入出力は子プロセス専用のパイプ。既存タブの表示・遷移・保存は行わない。
SESSION_REQUEST = """async (page) => {
    const cookies = await page.context().cookies(%s);
    return cookies.filter(c => %s.includes(c.domain.replace(/^\\./, '')));
}""" % (json.dumps([PROFILE_URL, MINER_URL]), json.dumps(DOMAINS))


async def authenticate(page: Page, path: Path) -> None:
    try:
        await login(page, path)
        return
    except LoginFailed:
        if path != DEFAULT_CREDENTIALS or not path.with_name(CHROME_OPT_IN).is_file():
            raise
    email, _ = read_credentials(path)
    await page.context.clear_cookies()
    try:
        await page.context.add_cookies(await chrome_cookies())
        if not await matches_account(page, email):
            raise LoginFailed('Chromeで登録アカウントのログインを確認できません。セラースプライトの会員画面を確認してください')
    except LoginFailed:
        await page.context.clear_cookies()
        raise
    except Exception:
        await page.context.clear_cookies()
        raise LoginFailed('Chromeから引き継いだセラースプライトの認証を確認できません') from None
    logger.info('Chromeのセラースプライトで登録アカウントを確認し、非表示ブラウザで続行します')


def extension_settings(path: Path) -> tuple[str, str]:
    with path.open('rb') as handle:
        server = tomllib.load(handle).get('mcp_servers', {}).get('playwright', {})
    args = server.get('args', [])
    package = next((a for a in args if re.fullmatch(r'@playwright/mcp@\d+\.\d+\.\d+', a)), None)
    token = server.get('env', {}).get('PLAYWRIGHT_MCP_EXTENSION_TOKEN')
    if (server.get('command') != 'npx' or '--extension' not in args or not package
            or not isinstance(token, str) or not token.strip() or server.get('enabled') is False):
        raise LoginFailed('CodexのPlaywright MCPのChrome拡張接続設定を確認してください')
    return package, token


def session_cookies(result: dict) -> list[dict]:
    if not result.get('isError'):
        for entry in result.get('content', []):
            _, heading, response = entry.get('text', '').partition('### Result\n')
            if not heading:
                continue
            try:
                cookies, _ = json.JSONDecoder().raw_decode(response.lstrip())
            except ValueError:
                break
            if isinstance(cookies, list) and cookies and all(
                isinstance(c, dict) and c.get('domain', '').removeprefix('.') in DOMAINS
                and 'url' not in c and c.get('name') and isinstance(c.get('value'), str)
                for c in cookies
            ):
                return cookies
    raise LoginFailed('Chromeからセラースプライトのログイン状態を取得できませんでした')


async def _exchange(process: asyncio.subprocess.Process) -> list[dict]:
    assert process.stdin and process.stdout

    async def send(message: dict) -> None:
        process.stdin.write((json.dumps({'jsonrpc': '2.0', **message}) + '\n').encode())
        await process.stdin.drain()

    async def call(number: int, method: str, params: dict) -> dict:
        await send({'id': number, 'method': method, 'params': params})
        while line := await process.stdout.readline():
            message = json.loads(line)
            if message.get('id') == number:
                if 'result' not in message:
                    break
                return message['result']
        raise LoginFailed('Playwright MCPのChrome拡張へ接続できませんでした')

    await call(1, 'initialize', {
        'protocolVersion': '2025-06-18', 'capabilities': {},
        'clientInfo': {'name': 'research-tool', 'version': '1'},
    })
    await send({'method': 'notifications/initialized'})
    result = await call(2, 'tools/call', {
        'name': 'browser_run_code_unsafe', 'arguments': {'code': SESSION_REQUEST},
    })
    return session_cookies(result)


async def _disconnect(process: asyncio.subprocess.Process) -> None:
    if process.stdin:
        process.stdin.close()
    for action in (None, signal.SIGTERM, signal.SIGKILL):
        if action is not None and process.returncode is None:
            try:
                os.killpg(process.pid, action)
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(process.wait(), 3)
            return
        except asyncio.TimeoutError:
            continue


async def chrome_cookies() -> list[dict]:
    root = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex')
    try:
        package, token = extension_settings(root / 'config.toml')
        env = {key: os.environ[key] for key in ('PATH', 'HOME', 'LANG', 'TMPDIR') if key in os.environ}
        env.update(PLAYWRIGHT_MCP_EXTENSION_TOKEN=token, npm_config_logs_max='0')
        with tempfile.TemporaryDirectory(prefix='sellersprite-mcp-') as folder:
            process = await asyncio.create_subprocess_exec(
                'npx', '--offline', '--yes', '--ignore-scripts', package, '--extension',
                '--snapshot-mode', 'none', '--output-dir', folder,
                cwd=folder, env=env, start_new_session=True, limit=1024 * 1024,
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            )
            assert process.stderr
            errors = asyncio.create_task(process.stderr.read())
            try:
                return await asyncio.wait_for(_exchange(process), 30)
            finally:
                await _disconnect(process)
                # 拡張の診断には接続先や秘密値が含まれるため、生の出力をログに転記しない。
                if await asyncio.wait_for(errors, 3) and process.returncode:
                    logger.warning('Chrome拡張接続が終了しました（終了コード %s）', process.returncode)
    except LoginFailed:
        raise
    except asyncio.TimeoutError:
        raise LoginFailed('Chrome拡張の接続がタイムアウトしました') from None
    except Exception:
        raise LoginFailed('Chrome拡張の接続設定またはPlaywright MCPの起動を確認してください') from None
