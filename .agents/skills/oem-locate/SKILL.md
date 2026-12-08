---
name: oem-locate
description: OEMシートでASIN・Amazon商品URL・1688商品URLからタブとセル位置を探す。「OEMのどこ」「行を探して」「位置検索」で使用。業務スキルからの位置確認にも使う。
---

# OEMの位置検索

検索処理は既存CLIに任せる。対象商品をまとめて1回で渡す。

```bash
cd ~/Documents/automation/marketar/research-tool
.venv/bin/python locate_rows.py <ASINまたは商品URL…>
```

- 引数のURLは引用符で囲む。Amazon.co.jp商品URLと1688のoffer URLに対応する。短縮URLは展開してから渡す。
- 全タブの `ASIN_SELL` と `LINK_*` 列を列コードで解決し、一括検索する。全セル・全行をLLMで再走査しない。
- JSONの `results[].matches` にタブ名・行・セル・列コード・`cell_url` が入る。重複は全件返るため、目的の業務タブを確認して選ぶ。
- 終了コードは0=全入力に一致、2=一部または全部が未検出、1=不正入力または実行失敗。失敗を未検出と扱わない。
- 報告には `cell_url` と `product_url` を使う。返った行番号は検索時点のものなので、書き込み直前に再実行する。
- シートへは書き込まない。商品名検索・他ブックの検索は対象外。
