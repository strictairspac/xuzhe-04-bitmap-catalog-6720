import pytest

from src.domain.scan import build_receipt, validate_package


def rack_map():
    return {
        "A-1": "东一架", "A-2": "东一架", "A-3": "东一架",
        "B-1": "东二架", "B-2": "东二架",
    }


MANIFEST = set(rack_map())


@pytest.mark.parametrize(
    "rack,reports,reason_fragment",
    [
        ("东一架", [{"code": "B-1", "outcome": "success"}], "错架"),
        ("东一架", [{"code": "A-1", "outcome": "success"}, {"code": "ZZ-9", "outcome": "success"}], "清单外"),
        ("东一架", [{"code": "A-1", "outcome": "success"}, {"code": "A-1", "outcome": "failure"}], "两种成败"),
        ("南四架", [{"code": "A-1", "outcome": "success"}], "架号"),
    ],
)
def test_whole_package_rejected(rack, reports, reason_fragment):
    ok, reason, normalized = validate_package(rack, reports, rack_map(), MANIFEST)
    assert ok is False
    assert normalized is None
    assert reason_fragment in reason


def test_clean_package_normalized_and_deduplicated():
    reports = [
        {"code": "A-1", "outcome": "success"},
        {"code": "A-2", "outcome": "failure"},
        {"code": "A-1", "outcome": "success"},
    ]
    ok, reason, normalized = validate_package("东一架", reports, rack_map(), MANIFEST)
    assert ok is True and reason is None
    assert sorted(normalized) == [("A-1", "success"), ("A-2", "failure")]


def test_receipt_ordered_by_manifest_and_counts():
    films = [
        {"code": "A-1", "rack": "东一架"},
        {"code": "B-1", "rack": "东二架"},
        {"code": "A-2", "rack": "东一架"},
    ]
    recorded = [
        {"code": "A-2", "rack": "东一架", "outcome": "failure"},
        {"code": "A-1", "rack": "东一架", "outcome": "success"},
        {"code": "B-1", "rack": "东二架", "outcome": "success"},
    ]
    receipt = build_receipt(
        run_id="r", input_id="i", manifest_checksum="c", films=films,
        recorded=recorded, package_counts={"accepted": 2, "rejected": 1}, sealed_at_ms=7,
    )
    assert [row["code"] for row in receipt["films"]] == ["A-1", "B-1", "A-2"]
    assert receipt["counts_by_rack"] == {
        "东一架": {"success": 1, "failure": 1, "total": 2},
        "东二架": {"success": 1, "failure": 0, "total": 1},
    }
    assert receipt["totals"] == {"success": 2, "failure": 1, "total": 3}
    assert receipt["sealed_at_ms"] == 7
