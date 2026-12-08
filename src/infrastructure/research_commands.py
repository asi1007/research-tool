from __future__ import annotations

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def search_volume_command(sheet: str | None) -> list[str]:
    return [
        sys.executable,
        str(PROJECT_ROOT / 'fill_search_volume.py'),
        *(['--sheet', sheet] if sheet else []),
    ]
