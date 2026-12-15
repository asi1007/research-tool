import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
from dotenv import load_dotenv
import requests

from src.infrastructure.env import require_env
from src.infrastructure.keepa_client import JAPAN_DOMAIN
from src.infrastructure.rival_gallery import attach
from src.usecases.rival_compare import compare, product_id, JST
from src.domain.value_objects.asin import Asin

ROOT = Path(__file__).resolve().parent
DAYS = 90

def fetch(ids: list[Asin]) -> list[dict]:
    params = dict(key=require_env("KEEPA_API_KEY"),domain=JAPAN_DOMAIN,asin=",".join(map(str,ids)),
                  history=1,rating=1,days=DAYS+5,stats=DAYS)
    try:
        response = requests.get("https://api.keepa.com/product",params=params,timeout=60)
        response.raise_for_status()
        return response.json()["products"]
    except requests.RequestException:
        raise SystemExit("Keepa取得失敗。通信とトークン残高を確認してください") from None

def render(path: Path, data: dict) -> None:
    template = (ROOT/"src/infrastructure/rival_compare.html").read_text()
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(template.replace("__DATA__",json.dumps(data,ensure_ascii=False).replace("<",r"\u003c")))

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("products",nargs=2,type=product_id)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--notes",type=Path)
    parser.add_argument("--reuse",action="store_true")
    args = parser.parse_args()
    if args.products[0] == args.products[1]:
        parser.error("異なる商品を指定してください")
    if args.reuse:
        content = args.out.read_text().split('id="payload">',1)[1].split("</script>",1)[0]
        data = json.loads(content)
        if [i["url"] for i in data["items"]] != [a.amazon_url for a in args.products]:
            parser.error("既存レポートの商品または順序が異なります")
    else:
        load_dotenv(ROOT/".env")
        end = datetime.now(JST).date()
        items = compare(args.products,fetch,end,DAYS)
        attach(items)
        data = dict(items=items,dates=[str(end-timedelta(days=i)) for i in reversed(range(DAYS))])
    if args.notes:
        data["notes"] = json.loads(args.notes.read_text())
    render(args.out,data)

if __name__ == "__main__":
    main()
