from __future__ import annotations

from typing import Protocol

from src.infrastructure.sellersprite_login import LoginFailed, is_auth_page
from src.usecases.search_volume import parse_volumes


class BrowserPage(Protocol):
    async def evaluate(self, source: str, payload: dict) -> dict: ...


class SellerSpriteVolumeClient:
    def __init__(self, request: BrowserPage, month: str) -> None:
        self.request = request
        self.month = month

    async def fetch(self, keywords: list[str]) -> dict[str, int]:
        result: dict[str, int] = {}
        page = 1
        while True:
            response = await self.request.evaluate(
                """async (payload) => {
                  const response = await fetch('/v3/api/keyword-miner', {
                    method:'POST', headers:{'Content-Type':'application/json'},
                    body:JSON.stringify(payload)
                  });
                  const result = {status:response.status, path:new URL(response.url).pathname};
                  if (response.status === 200) {
                    try { result.payload = await response.json(); }
                    catch (e) { if (!(e instanceof SyntaxError)) throw e; }
                  }
                  return result;
                }""",
                {'keywordList':keywords,'market':6,'pageNum':page,'pageSize':50,
                 'historyDate':self.month.replace('.', ''),'orderBy':None,'desc':True,
                 'filterRootWord':0,'matchType':0,'amazonChoice':False,
                 'keywordBidMatchType':'exact'},
            )
            if is_auth_page(response.get('path', '')) or response['status'] in (401, 403):
                raise LoginFailed('セラースプライトの認証を確認できません。検索数の照会を中断しました')
            if response['status'] != 200:
                raise RuntimeError(f"セラースプライトHTTPエラー: {response['status']}")
            payload = response.get('payload')
            if not isinstance(payload, dict):
                raise RuntimeError('セラースプライトから検索結果のJSONが返りませんでした')
            result.update({word:count for word,count in parse_volumes(payload,self.month).items() if word in keywords})
            total = payload['data'].get('total')
            if type(total) is not int or total < 0:
                raise ValueError('セラースプライトの検索結果件数が不正です')
            if page * 50 >= total:
                return result
            page += 1
