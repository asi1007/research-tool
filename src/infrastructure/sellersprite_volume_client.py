from __future__ import annotations

from typing import Protocol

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
                  if (response.status !== 200) return {status:response.status};
                  return {status:response.status,payload:await response.json()};
                }""",
                {'keywordList':keywords,'market':6,'pageNum':page,'pageSize':50,
                 'historyDate':self.month.replace('.', ''),'orderBy':None,'desc':True,
                 'filterRootWord':0,'matchType':0,'amazonChoice':False,
                 'keywordBidMatchType':'exact'},
            )
            if response['status'] != 200:
                raise RuntimeError(f"セラースプライトHTTPエラー: {response['status']}")
            payload = response['payload']
            result.update({word:count for word,count in parse_volumes(payload,self.month).items() if word in keywords})
            total = (payload.get('data') or {}).get('total', 0)
            if page * 50 >= total:
                return result
            page += 1
