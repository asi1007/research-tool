from __future__ import annotations

import pytest

from src.usecases.group_similar import build_group_order, build_move_requests, split_move_requests
from group_similar import inventory, validate_groups


def test_groups_across_tabs_keep_every_row_and_unrelated_order():
    original = {"安い": ["a", "b", "c"], "高い": ["d", "e"]}
    result = build_group_order(original, [["a", "d"], ["b", "e"]])
    assert result == {"安い": ["a", "d", "b", "e", "c"], "高い": []}


def test_rejects_unknown_and_overlapping_members():
    with pytest.raises(ValueError):
        build_group_order({"a": ["x", "y"]}, [["x", "missing"]])
    with pytest.raises(ValueError):
        build_group_order({"a": ["x", "y"]}, [["x", "y"], ["y"]])


def test_native_moves_match_final_order_and_are_idempotent():
    original = {"a": ["x", "u", "y"], "b": ["z", "v"]}
    wanted = {"a": ["x", "y", "z", "u"], "b": ["v"]}
    requests = build_move_requests(original, wanted, {"a": 10, "b": 20}, 48)
    assert any("moveDimension" in request for request in requests)
    assert any("cutPaste" in request for request in requests)
    grids = {10: ["H1", "H2", "H3", *original["a"]], 20: ["H1", "H2", "H3", *original["b"]]}
    for request in requests:
        if "moveDimension" in request:
            move = request["moveDimension"]
            source = move["source"]
            rows = grids[source["sheetId"]]
            start, end, dest = source["startIndex"], source["endIndex"], move["destinationIndex"]
            taken = rows[start:end]
            del rows[start:end]
            rows[dest if dest < start else dest - len(taken):dest if dest < start else dest - len(taken)] = taken
        elif "insertDimension" in request:
            dimension = request["insertDimension"]["range"]
            grids[dimension["sheetId"]].insert(dimension["startIndex"], None)
        elif "cutPaste" in request:
            cut = request["cutPaste"]
            source, dest = cut["source"], cut["destination"]
            grids[dest["sheetId"]][dest["rowIndex"]] = grids[source["sheetId"]][source["startRowIndex"]]
            grids[source["sheetId"]][source["startRowIndex"]] = None
        else:
            dimension = request["deleteDimension"]["range"]
            del grids[dimension["sheetId"]][dimension["startIndex"]:dimension["endIndex"]]
    assert grids == {10: ["H1", "H2", "H3", *wanted["a"]], 20: ["H1", "H2", "H3", *wanted["b"]]}
    assert build_move_requests(wanted, wanted, {"a": 10, "b": 20}, 48) == []


def test_inventory_keeps_parent_and_ranked_rival_together():
    values = {"自動調査1": [["ASIN_SELL", "TITLE_BUY", "RIVAL_RANK"], [], [],
        ["B0F7XLJP61", "封筒", ""], ["B0FBGJSVLK", "封筒50", "関連1"]]}
    records = inventory(values, {"自動調査1": 10})
    assert records[0]["block"] == records[1]["block"]
    with pytest.raises(ValueError, match="切り離す"):
        validate_groups(records, [{"members": [records[0]["id"]]}])
    assert validate_groups(records, [{"members": [r["id"] for r in records]}]) == [["10:4", "10:5"]]


def test_business_status_is_not_merged_with_research():
    records = [{"id": "a", "block": "a", "scope": "リリース"},
               {"id": "b", "block": "b", "scope": "自動調査"}]
    with pytest.raises(ValueError, match="業務区分"):
        validate_groups(records, [{"members": ["a", "b"]}])


def test_batches_never_separate_insert_cut_and_delete():
    requests = build_move_requests({"a": ["x", "y"], "b": ["z", "v"]},
        {"a": ["x", "z", "v", "y"], "b": []}, {"a": 1, "b": 2}, 48)
    batches = split_move_requests(requests, limit=4)
    assert [request for batch in batches for request in batch] == requests
    assert all(len(batch) <= 4 for batch in batches)
    assert all("insertDimension" in batch[0] and "deleteDimension" in batch[-1] for batch in batches)


def test_default_limits_work_per_sheets_transaction():
    requests = [{"moveDimension": {"row": row}} for row in range(41)]
    batches = split_move_requests(requests)
    assert [len(batch) for batch in batches] == [20, 20, 1]


def test_inventory_reads_oem_group_name() -> None:
    from group_similar import inventory

    records = inventory(
        {"自動調査": [["ASIN_SELL", "OEM_GROUP_NAME"], [], [], ["B0B8RRB21K", "緊急脱出ハンマー"]]},
        {"自動調査": 123},
    )
    assert records[0]["group_name"] == "緊急脱出ハンマー"
