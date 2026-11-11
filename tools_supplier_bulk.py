from __future__ import annotations

import fcntl
import subprocess
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
# 定期実行と同じロックを取る。掴んでいる間は update_research.py が見送られるので、
# 同じシートへ並行して書き込むことがない
LOCK_PATH = PROJECT_ROOT / ".update_research.lock"


def main(argv: list[str]) -> int:
    log_path = PROJECT_ROOT / "logs" / f"supplier_bulk_{datetime.now():%m%d%H%M}.log"
    log_path.parent.mkdir(exist_ok=True)
    handle = LOCK_PATH.open("w")
    print(f"ロック待ち: {LOCK_PATH}", flush=True)
    fcntl.flock(handle, fcntl.LOCK_EX)
    print(f"ロック取得 → 実行開始 {datetime.now():%H:%M}  ログ: {log_path}", flush=True)
    try:
        with log_path.open("w") as log:
            completed = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "find_supplier_auto.py"), *argv],
                cwd=PROJECT_ROOT,
                stdout=log,
                stderr=subprocess.STDOUT,
                check=False,
            )
        print(f"終了 {datetime.now():%H:%M} exit={completed.returncode}", flush=True)
        return completed.returncode
    finally:
        handle.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
