---
name: seller-research
description: Amazon.co.jpのセラーURLから出品商品を全ページ調査し、OEMリサーチシートへセラー別に登録する。「このセラーの商品調査」「OEMシートに登録」で使う。
---

# セラー商品調査

作業場所は `/Users/wadaatsushi/Documents/automation/marketar/research-tool`。プロジェクトの `CLAUDE.md` を読む。

対象は渡されたセラーの出品一覧。全市場の新商品探索や1688仕入先調査へは広げない。ユーザーが範囲を指定したら、その範囲を優先する。

```bash
.venv/bin/python seller_research.py collect '<セラーURL>' --output data/seller_<セラーID>_<YYYY-MM-DD>.json
.venv/bin/python seller_research.py write data/seller_<セラーID>_<YYYY-MM-DD>.json --dry-run
.venv/bin/python seller_research.py write data/seller_<セラーID>_<YYYY-MM-DD>.json
.venv/bin/python fetch_products.py --sheet 商品調査_<セラーID> --interval auto --checkpoint 5
.venv/bin/python seller_research.py formulas --sheet 商品調査_<セラーID>
```

- `collect` はPlaywright headlessで「次へ」がなくなるまで取得する。空一覧・ページ巡回異常・ページ上限到達はエラーにし、途中一覧を登録しない。画面に結果件数があるときは取得件数と照合する。バリエーション全子ASINや在庫切れ商品の全数を保証する調査ではない。
- 取得後に件数を伝え、価格・月間購入表示・評価・レビュー数を確認して登録する。月間購入の「N点以上」は備考に原文を残し、正確な販売数として入力しない。表示がない場合も0とは扱わない。
- 書込先はOEMリサーチブック（`.env` の `RESEARCH_SPREADSHEET_ID`）内の `商品調査_<セラーID>`。初回は「優先」のヘッダー3行を継承したタブを作る。既存の候補タブへ自動で振り分けない。`--sheet` で明示変更可能。
- 書込直前にタブを再読取し、列コードに従って末尾へ追記する。同じタブの既存ASINは再登録しない。別タブで既に調査済みでもセラー別一覧には載せる。ASINは商品へのHYPERLINKにする。
- API補完は既存の空欄補完CLIを使う。Keepa残量が不足する場合は補充待ちになるため進捗を伝える。取得失敗を0で埋めない。今回のブラウザ観測価格は上書きしない。
- `formulas` は「優先」の既存式を列コードと行番号に合わせて空欄へ補う。仕入先未調査のため購入価格・利益・ROIを推測しない。仕入価格がない行の利益・ROIの `#N/A` は未算定を表す。
- 完了時は書込先タブのリンク、登録件数、補完できなかった項目を報告する。再実行して追加0件になることを確認すれば重複登録も検証できる。

headlessで遮断・認証が確認された場合のみ、利用可能なPlaywright拡張接続へ切り替える。セッション引継ぎ・自分が開いたタブの終了処理はプロジェクトの共通ルールに従う。

## OEMの位置を探すとき

ASIN・Amazon URL・1688 URLからOEMのタブや行を探す場合は、[oem-locate](../oem-locate/SKILL.md)の `locate_rows.py` を使う。複数商品をまとめて渡し、全タブ・全行をその場のスクリプトやLLMで再走査しない。業務CLIに既存の行再解決処理がある場合はそのまま使う。
