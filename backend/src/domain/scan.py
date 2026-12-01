"""复扫回传（扫描班按架交片）的纯业务判定与回执构建。

约定：
- 一个包裹（package）只属于一个架号，包裹内的每一片都必须落在该架上且出现在复扫清单内。
- 包裹内同一底片若报出两种成败，或混入错架/清单外底片，整包不入账。
- 录片是幂等的：同一底片只会记录一次成败。
- 回执按清单顺序固化每片结果，封单后不再变化。
"""

from collections import Counter

from src.constants import ScanOutcome


def validate_package(
    rack: str,
    reports: list[dict],
    rack_by_code: dict[str, str],
    manifest_codes: set[str],
) -> tuple[bool, str | None, list[tuple[str, str]] | None]:
    """校验一个包裹。返回 (是否可入账, 拒绝原因, 去重后的 [(code, outcome)])。"""
    manifest_racks = set(rack_by_code.values())
    if rack not in manifest_racks:
        return False, "架号不在复扫清单内", None

    outcomes: dict[str, set[str]] = {}
    for report in reports:
        outcomes.setdefault(report["code"], set()).add(report["outcome"])
    for code, verdicts in outcomes.items():
        if len(verdicts) > 1:
            return False, f"同一底片报出两种成败：{code}", None

    for code in outcomes:
        if code not in manifest_codes:
            return False, f"清单外底片：{code}", None
        if rack_by_code[code] != rack:
            return False, f"错架底片：{code} 应属 {rack_by_code[code]}", None

    normalized = [(code, next(iter(verdicts))) for code, verdicts in outcomes.items()]
    return True, None, normalized


def build_receipt(
    run_id: str,
    input_id: str,
    manifest_checksum: str,
    films: list[dict],
    recorded: list[dict],
    package_counts: dict[str, int],
    sealed_at_ms: int,
) -> dict:
    """按清单顺序固化回执。recorded 为已入账的全部底片结果。"""
    outcome_by_code = {row["code"]: row["outcome"] for row in recorded}
    ordered = [
        {"code": film["code"], "rack": film["rack"], "outcome": outcome_by_code[film["code"]]}
        for film in films
    ]
    by_rack = Counter(item["rack"] for item in ordered)
    success_by_rack = Counter(
        item["rack"] for item in ordered if item["outcome"] == ScanOutcome.SUCCESS
    )
    counts_by_rack = {
        rack: {
            "success": success_by_rack[rack],
            "failure": total - success_by_rack[rack],
            "total": total,
        }
        for rack, total in sorted(by_rack.items())
    }
    success = sum(1 for item in ordered if item["outcome"] == ScanOutcome.SUCCESS)
    return {
        "run_id": run_id,
        "input_id": input_id,
        "manifest_checksum": manifest_checksum,
        "sealed_at_ms": sealed_at_ms,
        "films": ordered,
        "counts_by_rack": counts_by_rack,
        "totals": {"success": success, "failure": len(ordered) - success, "total": len(ordered)},
        "packages": package_counts,
    }
