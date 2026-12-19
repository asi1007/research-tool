from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from src.domain.value_objects.asin import Asin


def japan_today() -> date:
    return datetime.now(ZoneInfo("Asia/Tokyo")).date()


class SqliteMissingProductFields:
    def __init__(self, path: Path, book: str, today: Callable[[], date] = japan_today) -> None:
        self.path = path
        self.book = book
        self.today = today
        self._day: date | None = None
        self._records: dict[str, frozenset[str]] = {}

    def unavailable_today(self, asin: Asin) -> frozenset[str]:
        day = self.today()
        if day != self._day:
            self._records = self._load(day)
            self._day = day
        return self._records.get(str(asin), frozenset())

    def _load(self, day: date) -> dict[str, frozenset[str]]:
        if not self.path.exists():
            return {}
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute(
                "SELECT asin, fields FROM missing WHERE book = ? AND checked_on = ?",
                (self.book, day.isoformat()),
            )
            return {asin: frozenset(json.loads(fields)) for asin, fields in rows}

    def record(self, asin: Asin, fields: frozenset[str]) -> None:
        if self.unavailable_today(asin) == fields:
            return
        day = self.today().isoformat()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS missing (book TEXT, asin TEXT, "
                "checked_on TEXT, fields TEXT, PRIMARY KEY (book, asin))"
            )
            db.execute("DELETE FROM missing WHERE checked_on < ?", (day,))
            db.execute(
                "INSERT OR REPLACE INTO missing VALUES (?, ?, ?, ?)",
                (self.book, str(asin), day, json.dumps(sorted(fields))),
            )
        self._records[str(asin)] = fields
