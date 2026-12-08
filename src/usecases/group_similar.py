from __future__ import annotations

from collections import Counter


def build_group_order(original: dict[str, list[str]], groups: list[list[str]]) -> dict[str, list[str]]:
    known = {member for rows in original.values() for member in rows}
    memberships: dict[str, list[str]] = {}
    for group in groups:
        if not group or len(set(group)) != len(group):
            raise ValueError("空または重複のあるグループです")
        for member in group:
            if member not in known or member in memberships:
                raise ValueError(f"不明または複数グループに属する行: {member}")
            memberships[member] = group
    emitted: set[str] = set()
    result: dict[str, list[str]] = {}
    for sheet, rows in original.items():
        result[sheet] = []
        for member in rows:
            if member in emitted:
                continue
            group = memberships.get(member, [member])
            result[sheet].extend(group)
            emitted.update(group)
    return result


def build_move_requests(
    original: dict[str, list[str]], desired: dict[str, list[str]], sheet_ids: dict[str, int], width: int
) -> list[dict]:
    if Counter(x for rows in original.values() for x in rows) != Counter(x for rows in desired.values() for x in rows):
        raise ValueError("移動前後の行が一致しません")
    current = {sheet: list(rows) for sheet, rows in original.items()}
    requests: list[dict] = []
    for dest_sheet, wanted in desired.items():
        for position, member in enumerate(wanted):
            if position < len(current[dest_sheet]) and current[dest_sheet][position] == member:
                continue
            source_sheet = next(sheet for sheet, rows in current.items() if member in rows)
            source_position = current[source_sheet].index(member)
            source_row, dest_row = source_position + 3, position + 3
            source_id, dest_id = sheet_ids[source_sheet], sheet_ids[dest_sheet]
            if source_sheet == dest_sheet:
                requests.append({"moveDimension": {
                    "source": {"sheetId": source_id, "dimension": "ROWS", "startIndex": source_row, "endIndex": source_row + 1},
                    "destinationIndex": dest_row if dest_row < source_row else dest_row + 1,
                }})
            else:
                requests.extend([
                    {"insertDimension": {"range": {"sheetId": dest_id, "dimension": "ROWS", "startIndex": dest_row, "endIndex": dest_row + 1}, "inheritFromBefore": True}},
                    {"cutPaste": {
                        "source": {"sheetId": source_id, "startRowIndex": source_row, "endRowIndex": source_row + 1, "startColumnIndex": 0, "endColumnIndex": width},
                        "destination": {"sheetId": dest_id, "rowIndex": dest_row, "columnIndex": 0}, "pasteType": "PASTE_NORMAL",
                    }},
                    {"deleteDimension": {"range": {"sheetId": source_id, "dimension": "ROWS", "startIndex": source_row, "endIndex": source_row + 1}}},
                ])
            current[source_sheet].pop(source_position)
            current[dest_sheet].insert(position, member)
    if current != desired:
        raise ValueError("移動計画が目標の並びと一致しません")
    return requests


def split_move_requests(requests: list[dict], limit: int = 20) -> list[list[dict]]:
    if limit < 3:
        raise ValueError("切り取り移動には最低3リクエスト必要です")
    batches: list[list[dict]] = []
    batch: list[dict] = []
    index = 0
    while index < len(requests):
        size = 3 if "insertDimension" in requests[index] else 1
        operation = requests[index:index + size]
        if len(operation) != size or size == 3 and (
            "cutPaste" not in operation[1] or "deleteDimension" not in operation[2]
        ):
            raise ValueError("切り取り移動のリクエストが揃っていません")
        if batch and len(batch) + size > limit:
            batches.append(batch)
            batch = []
        batch.extend(operation)
        index += size
    if batch:
        batches.append(batch)
    return batches
