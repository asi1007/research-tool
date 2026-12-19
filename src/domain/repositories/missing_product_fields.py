from typing import Protocol

from src.domain.value_objects.asin import Asin


class MissingProductFields(Protocol):
    def unavailable_today(self, asin: Asin) -> frozenset[str]: ...

    def record(self, asin: Asin, fields: frozenset[str]) -> None: ...
