# OEM位置検索 Implementation Plan

> **For agentic workers:** superpowers:executing-plans に沿って現在のセッションで実装。

**Goal:** 商品識別子からOEMの全一致位置を返す。
**Architecture:** 既存Asin/OfferIdを再利用。純粋検索UseCaseと読取専用Repository、CLIを分ける。
**Tech Stack:** Python / gspread / pytest
**Spec:** ../specs/2026-11-13-oem-locate-design.md

## Global Constraints
列コードで列を解決。全タブ対象。書込なし。位置キャッシュなし。

## Review Focus
- 列の移動・欠落: 固定インデックスに依存しない。
- URLとHYPERLINK数式: 同一商品を一致させる。
- 重複: 全セルを返す。
- 未検出・不正入力: 区別する。
- API失敗: 未検出と混同せず非ゼロ終了。

### Task 1: 検索と一括読取
- [x] src/tests/test_locate_rows.pyに正規化・列移動・重複・未検出と一括読取のテストを先に書く。
- [x] pytestで失敗を確認する。
- [x] src/usecases/locate_rows.pyとsrc/infrastructure/row_location_repository.pyを実装する。
- [x] locate_rows.py CLIを作り、テストと実シートの読取で検証する。

### Task 2: スキル連携
- [x] oem-locateスキルを作成し、該当業務スキルに参照を追加する。
- [x] READMEに利用例を追加し、全体テストを実行する。

コミットは依頼されていないため行わない。既存の未コミット変更を保持する。

検証: 全体784テスト成功。実シートでASINと1688 URLの一致3セルを確認。スキル検証成功。
