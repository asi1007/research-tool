from __future__ import annotations

import argparse
import fcntl
import logging
import subprocess
import sys
from pathlib import Path
from typing import IO

from src.infrastructure.logging_config import configure_logging
from src.infrastructure.research_commands import search_volume_command

PROJECT_ROOT = Path(__file__).resolve().parent
DISCOVER_MAX_LOOKUPS = 150
# Keepa の補充レートで1件12秒。1回で溜まりを全部さらうと次の起動までに終わらず、
# ロックに弾かれ続けて後続の工程（数式・仕入先）へ永久に進めない
FETCH_LIMIT_PER_SHEET = 30
# 工程ごとの「想定内の終了」。1688 のキャプチャ(2)と遮断(3)は相手側の事情で、
# ジョブの障害ではない。ここで非ゼロを返すと Slack 通知が鳴り続け本当の失敗が埋もれる
EXPECTED_EXIT_CODES: dict[str, set[int]] = {"find_supplier_auto.py": {2, 3}}
# 同じシートへ並行して書き込むと読み取り時の行番号がずれる。入口をこの1本に絞る前提のロック
LOCK_PATH = PROJECT_ROOT / ".update_research.lock"

logger = logging.getLogger("update_research")


def _sheet_option(sheet: str | None) -> list[str]:
    return ["--sheet", sheet] if sheet else []


def drop_command(sheet: str | None) -> list[str]:
    return [
        sys.executable,
        str(PROJECT_ROOT / "drop_marked.py"),
        *_sheet_option(sheet),
    ]


def fetch_command(sheet: str | None) -> list[str]:
    return [
        sys.executable,
        str(PROJECT_ROOT / "fetch_products.py"),
        *(_sheet_option(sheet) or ["--all"]),
        "--interval",
        "auto",
        "--limit",
        str(FETCH_LIMIT_PER_SHEET),
    ]


def formula_command(sheet: str | None) -> list[str]:
    return [
        sys.executable,
        str(PROJECT_ROOT / "fill_formulas.py"),
        *_sheet_option(sheet),
    ]


def supplier_command(sheet: str | None) -> list[str]:
    return [
        sys.executable,
        str(PROJECT_ROOT / "find_supplier_auto.py"),
        *_sheet_option(sheet),
    ]


def discover_command(sheet: str | None) -> list[str]:
    return [
        sys.executable,
        str(PROJECT_ROOT / "discover_products.py"),
        *(_sheet_option(sheet) or ["--all-sheets"]),
        "--max-lookups",
        str(DISCOVER_MAX_LOOKUPS),
    ]


def steps(args: argparse.Namespace) -> list[list[str]]:
    commands = [
        drop_command(args.sheet),
        fetch_command(args.sheet),
        formula_command(args.sheet),
        [sys.executable, str(PROJECT_ROOT / "fill_keywords.py"), *_sheet_option(args.sheet)],
        search_volume_command(args.sheet),
        supplier_command(args.sheet),
    ]
    if args.discover:
        # 価格帯別にログインせず、全タブの検索数を一度に取り、季節商品の移動まで済ませる。
        commands.insert(0, [*discover_command(args.sheet), "--no-keywords", "--no-seasonal"])
        commands.insert(-1, [sys.executable, str(PROJECT_ROOT / "move_seasonal.py"), *_sheet_option(args.sheet)])
    return commands


def run(args: argparse.Namespace) -> int:
    commands = steps(args)
    if args.dry_run:
        for command in commands:
            print(" ".join(command))
        return 0

    exit_code = 0
    for command in commands:
        step = Path(command[1]).name
        logger.info("工程を開始します", extra={"context": {"step": step, "sheet": args.sheet}})
        step_exit_code = subprocess.run(command, cwd=PROJECT_ROOT, check=False).returncode
        if step_exit_code in EXPECTED_EXIT_CODES.get(step, set()):
            logger.warning(
                "工程を想定内の終了で切り上げました",
                extra={"context": {"step": step, "exit_code": step_exit_code}},
            )
            continue
        if step_exit_code:
            logger.error(
                "工程が失敗しました",
                extra={"context": {"step": step, "exit_code": step_exit_code}},
            )
        exit_code = exit_code or step_exit_code
    return exit_code


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="リサーチシートの印の移動・商品情報・数式・検索ワード・検索数・仕入先を順に更新する"
    )
    parser.add_argument("--sheet", help="対象タブ（省略時は各工程の既定＝自動調査タブすべて）")
    parser.add_argument(
        "--discover", action="store_true", help="先に Keepa で新商品を探して積む"
    )
    parser.add_argument("--dry-run", action="store_true", help="実行せず工程のコマンドだけ出す")
    parser.add_argument("--debug", action="store_true", help="DEBUGログを出力する")
    parser.add_argument("--group-command", nargs=argparse.REMAINDER, help="類似品の判定から検証まで更新を予約する")
    args = parser.parse_args(argv)
    if args.group_command is not None and (not args.group_command or args.discover or args.sheet):
        parser.error("--group-command は実行コマンドを指定し、更新オプションとは分けてください")
    return args


def acquire_lock(path: Path) -> IO[str] | None:
    handle = path.open("a")
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        return None
    return handle


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    configure_logging(logging.DEBUG if args.debug else logging.INFO)
    if args.dry_run:
        return 0 if args.group_command else run(args)

    # 定期整理は判定中も予約する。適用CLIが行移動時に取る更新ロックとは分ける。
    with LOCK_PATH.with_suffix(".schedule.lock").open("a") as reservation:
        mode = fcntl.LOCK_EX if args.group_command else fcntl.LOCK_SH
        if not (args.discover or args.group_command):
            mode |= fcntl.LOCK_NB
        try:
            fcntl.flock(reservation, mode)
        except BlockingIOError:
            logger.info("類似品整理の実行中のため毎時更新を見送ります")
            return 0
        if args.group_command:
            return subprocess.run(args.group_command, cwd=PROJECT_ROOT, check=False).returncode
        return run_update(args)


def run_update(args: argparse.Namespace) -> int:
    handle = acquire_lock(LOCK_PATH)
    if handle is None:
        logger.warning(
            "前回の実行が終わっていないので見送りました",
            extra={"context": {"lock": str(LOCK_PATH)}},
        )
        return 0
    try:
        return run(args)
    finally:
        handle.close()


if __name__ == "__main__":
    sys.exit(main())
