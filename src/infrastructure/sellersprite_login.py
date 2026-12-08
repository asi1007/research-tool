from __future__ import annotations

import json
from pathlib import Path

from playwright.async_api import Page

LOGIN_URL = 'https://www.sellersprite.com/jp/w/user/login'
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


async def login(page: Page, credentials_path: Path) -> None:
    email, password = read_credentials(credentials_path)
    try:
        await page.goto(LOGIN_URL, wait_until='domcontentloaded')
        await page.locator('input[name=email]:visible').fill(email)
        await page.locator('input[name=password_otn]:visible').fill(password)
        await page.locator('button[type=submit]:visible').click()
        await page.wait_for_url(lambda url: '/w/user/login' not in str(url), timeout=30000)
    except Exception:
        raise RuntimeError('セラースプライトの自動ログインに失敗しました。認証・アクセス制限を確認してください') from None
