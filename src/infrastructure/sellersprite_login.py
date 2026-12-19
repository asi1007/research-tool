from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

from playwright.async_api import Page

LOGIN_URL = 'https://www.sellersprite.com/jp/w/user/login'
PROFILE_URL = 'https://www.sellersprite.com/v2/me'
MINER_URL = 'https://www.sellersprite.com/jp/v3/keyword-miner'
DEFAULT_CREDENTIALS = Path.home() / '.config/sellersprite/credentials.json'


def read_credentials(path: Path) -> tuple[str, str]:
    if path.stat().st_mode & 0o077 or path.parent.stat().st_mode & 0o077:
        raise ValueError('セラースプライト認証ファイルは権限600、親ディレクトリは700にしてください')
    credentials = json.loads(path.read_text())
    email, password = credentials.get('email'), credentials.get('password')
    if not isinstance(email, str) or not email or not isinstance(password, str) or not password:
        raise ValueError('セラースプライト認証ファイルにemailとpasswordが必要です')
    return email, password


def validate_session(path: Path) -> None:
    if path.stat().st_mode & 0o077:
        raise ValueError('セッションファイルは権限600にしてください')


def is_auth_page(url: str) -> bool:
    path = urlsplit(url).path.rstrip('/')
    return path.endswith(('/w/user/login', '/w/user/signin', '/w/user/signup'))


class LoginFailed(RuntimeError):
    pass


class PasswordRejected(LoginFailed):
    pass


def _revision(path: Path) -> str:
    stat = path.stat()
    return f'{stat.st_ino}-{stat.st_mtime_ns}'


def _rejection(path: Path) -> Path:
    return path.with_name(f'.{path.name}.rejected')


def record_rejection(path: Path, revision: str) -> None:
    # 認証情報そのものやハッシュを複製せず、拒否されたファイルの版だけを記録する。
    if _revision(path) == revision:
        marker = _rejection(path)
        with os.fdopen(os.open(marker, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600), 'w') as f:
            f.write(revision)


async def login(page: Page, credentials_path: Path) -> None:
    revision = _revision(credentials_path)
    email, password = read_credentials(credentials_path)
    marker = _rejection(credentials_path)
    if marker.exists() and marker.read_text() == revision:
        raise PasswordRejected('拒否されたパスワードの再送を中止しました。fill_search_volume.py --set-password で更新してください')
    try:
        await _sign_in(page, email, password)
    except PasswordRejected:
        record_rejection(credentials_path, revision)
        raise


async def _sign_in(page: Page, email: str, password: str) -> None:
    try:
        await page.goto(LOGIN_URL, wait_until='load')
        await page.locator('input[name=email]:visible').fill(email)
        await page.locator('input[name=password_otn]:visible').fill(password)
        await page.locator('button[type=submit]:visible').click()
        await page.wait_for_url(lambda url: '/w/user/login' not in str(url), timeout=30000)
    except Exception:
        raise LoginFailed('セラースプライトの自動ログインに失敗しました。認証・アクセス制限を確認してください') from None
    if is_auth_page(page.url):
        message = await page.locator('body').inner_text()
        if isinstance(message, str) and 'パスワードエラー' in message:
            raise PasswordRejected('セラースプライトがパスワードを拒否しました。連続送信は避けてください')
        raise LoginFailed('セラースプライトの認証後にログイン画面へ戻りました。アカウントの利用状態を確認してください')


async def matches_account(page: Page, email: str) -> bool:
    # 未ログインのトップページにも非表示のログアウトリンクがある。
    await page.goto(PROFILE_URL, wait_until='load')
    if urlsplit(page.url)[:3] != urlsplit(PROFILE_URL)[:3]:
        return False
    text = await page.locator('body').inner_text()
    addresses = await page.locator('input[type=email]:visible, input[name=email]:visible').evaluate_all(
        '(inputs) => inputs.map(input => input.value)'
    )
    expected = email.strip().casefold()
    boundary = r'[a-z0-9_.+@-]'
    pattern = rf'(?<!{boundary}){re.escape(expected)}(?!{boundary})'
    return any(value.strip().casefold() == expected for value in addresses) or bool(re.search(pattern, text.casefold()))


async def update_password(page: Page, path: Path, password: str) -> None:
    revision = _revision(path)
    email, _ = read_credentials(path)
    await _sign_in(page, email, password)
    if not await matches_account(page, email):
        raise RuntimeError('登録アカウントのログインを確認できなかったため保存していません')
    data = json.loads(path.read_text())
    data['password'] = password
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
            if _revision(path) != revision:
                raise RuntimeError('認証中に保存情報が変更されたため中止しました')
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
    _rejection(path).unlink(missing_ok=True)
