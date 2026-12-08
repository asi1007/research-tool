from __future__ import annotations

import math
import re
import unicodedata


def numeric_measurement(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        normalized = unicodedata.normalize('NFKC', value).strip()
        if re.fullmatch(r'[+-]?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]+)?', normalized):
            return float(normalized.replace(',', ''))
    return None


def order_groups(groups: list[dict], metrics: dict[str, tuple[float | None, float | None]]) -> list[str]:
    seen: set[str] = set()
    for group in groups:
        if not group['members']:
            raise ValueError('空のグループです')
        for member in group['members']:
            if member in seen:
                raise ValueError('商品が複数回指定されています')
            seen.add(member)
            if member not in metrics:
                raise ValueError(f'商品指標がありません: {member}')
            values = metrics[member]
            if any(value is not None and (not math.isfinite(value) or value < 0) for value in values):
                raise ValueError(f'原価・販売数量が未取得または不正です: {member}')
    ranked = sorted(groups, key=lambda group: min(
        (metrics[member][0] for member in group['members'] if metrics[member][0] is not None),
        default=float('inf')))
    return [member for group in ranked for member in
            sorted(group['members'], key=lambda member: metrics[member][1] if metrics[member][1] is not None else float('-inf'), reverse=True)]
