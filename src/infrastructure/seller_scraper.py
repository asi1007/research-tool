from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo
from playwright.async_api import async_playwright
from src.infrastructure.rival_scraper import PROFILE_DIR, USER_AGENT, RivalScraper
from src.usecases.seller_research import seller_id_from_url

CARD_SCRIPT = r'''() => Array.from(document.querySelectorAll('[data-component-type="s-search-result"][data-asin]')).filter(el => !el.querySelector('[data-component-type="sp-sponsored-result"]') && !/スポンサー|Sponsored/.test(el.innerText.slice(0,100))).map(el => {
 const text=el.innerText;
 const sales=text.match(/過去1か月で[^\n]+/);
 const rating=el.querySelector('.a-icon-alt');
 const reviews=el.querySelector('a[href*="customerReviews"] .a-size-base') || el.querySelector('span.s-underline-text');
 const price=el.querySelector('.a-price .a-offscreen');
 return {asin:el.dataset.asin,title:el.querySelector('h2')?.innerText?.trim() || '',image:el.querySelector('img.s-image')?.src || '',price:price ? Number(price.innerText.replace(/[^0-9.]/g,'')) : null,sales_badge:sales?.[0] || '',rating:rating?.innerText || '',reviews:reviews?.innerText || ''};
})'''


async def collect_seller(url: str, max_pages: int = 100) -> dict:
    seller = seller_id_from_url(url)
    products: dict[str, dict] = {}
    pages: list[str] = []
    async with async_playwright() as playwright:
        context = await playwright.chromium.launch_persistent_context(str(PROFILE_DIR), headless=True, locale='ja-JP', user_agent=USER_AGENT)
        try:
            page = await context.new_page()
            current = url
            for _ in range(max_pages):
                if current in pages:
                    raise RuntimeError('ページ巡回がループしました')
                await RivalScraper()._goto(page, current)
                cards = await page.evaluate(CARD_SCRIPT)
                if not cards:
                    raise RuntimeError('商品一覧を取得できません。遮断・認証・検索条件を確認してください')
                pages.append(current)
                for product in cards:
                    if product['asin'] not in products:
                        product['rank'] = len(products)+1
                        products[product['asin']] = product
                next_link = page.locator('a.s-pagination-next')
                if not await next_link.count():
                    break
                current = await next_link.first.evaluate('(el) => el.href')
                if seller_id_from_url(current) != seller:
                    raise RuntimeError('別セラーへのページ遷移を拒否しました')
            else:
                raise RuntimeError('ページ数上限に達しました。未完了一覧は登録しません')
            summary = await page.locator('body').inner_text()
            return {'seller':seller,'surveyed_on':datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat(),'source_url':url,'pages':pages,'products':list(products.values()),'last_page_summary':summary[:2000]}
        finally:
            await context.close()
