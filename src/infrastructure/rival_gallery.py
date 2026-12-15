import base64
import json
import re
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse
import requests
from playwright.sync_api import Page, sync_playwright, Error

def embedded(url: str) -> str:
    host = urlparse(url).hostname or ""
    if not url.startswith("https://") or not host.endswith((".media-amazon.com",".ssl-images-amazon.com")):
        raise ValueError("Amazon画像のURLを確認してください")
    response = requests.get(url,timeout=30)
    response.raise_for_status()
    mime = response.headers["Content-Type"].split(";")[0]
    if mime not in ("image/jpeg","image/png","image/webp","image/avif","image/gif"):
        raise ValueError("画像を取得できません")
    return f"data:{mime};base64,"+base64.b64encode(response.content).decode()

def gallery(page: Page, item: dict) -> tuple[list[str],list[str]]:
    page.goto(item["url"],wait_until="domcontentloaded",timeout=45000)
    page.wait_for_selector("#productTitle",timeout=7000)
    if page.locator("input#ASIN").count() and page.locator("input#ASIN").first.input_value() != item["url"].split("/")[-1]:
        raise ValueError("バリエーションが異なります")
    match = re.search(r"colorImages':\s*\{\s*'initial':\s*A\.\$\.parseJSON\('(\[.*?\])'\)",page.content())
    pictures = json.loads(match[1]) if match else []
    main = [pic.get("hiRes") or pic["large"] for pic in pictures]
    extra = page.locator("#aplus img").evaluate_all("""els=>els.map(e=>e.dataset.src||e.getAttribute('data-a-hires')||e.src).filter(x=>x.includes('/images/')&&!x.includes('transparent-pixel'))""")
    return main,list(dict.fromkeys(extra))

def attach(items: list[dict]) -> None:
    with sync_playwright() as pw, ThreadPoolExecutor(max_workers=4) as pool:
        browser = pw.chromium.launch(headless=True)
        for item in items:
            page = browser.new_page(locale="ja-JP")
            try:
                main,extra = gallery(page,item)
            except (Error, json.JSONDecodeError):
                main,extra = [],[]
            page.close()
            item["source"] = "Amazon" if main else "Keepa（現行画像は要照合）"
            urls = main or ["https://m.media-amazon.com/images/I/"+x for x in item["images"]]
            item["images"] = list(pool.map(embedded,urls))
            item["extra"] = list(pool.map(embedded,extra))
        browser.close()
