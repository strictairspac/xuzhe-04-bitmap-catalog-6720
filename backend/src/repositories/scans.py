"""复扫回传的持久化编排：按架加锁入账、幂等包、封单与冻结回执。

并发与正确性要点（无锁序死锁）：
- 入账只对**本架**的 ``scan_racks`` 行取排他锁，且全程只持这一把业务锁，
  因此各架入账互相并行，一架卡住不会挡住其他架。
- 封单按架号排序逐个取**全部**架行的排他锁：既等待所有在途入账提交，
  又在持锁后读取稳定快照，因此回执一定收全封单前已入账的结果。
- 全程 READ COMMITTED，规避 MySQL REPEATABLE READ 的旧快照。
- 入账与封单都只按“单架→多架排序”的同一方向加锁，不构成环，无死锁；
  并以瞬时错误重放作为兜底。
- 封单成功后 ``scan_seals`` 落库，之后任何查询都原样返回同一份回执。
- 封单条件可完全由持久化状态重建，因此最后一包入账后即便进程重启也能补封。
"""

from contextlib import contextmanager
from functools import wraps
from time import sleep

from sqlalchemy import func, select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError, OperationalError

from src.constants import Action, PackageStatus, Status
from src.database import engine
from src.domain.scan import build_receipt, validate_package
from src.encoding import checksum, new_id, now_ms
from src.models import (
    inputs, results, runs, scan_films, scan_manifests, scan_packages, scan_racks,
    scan_sessions, scan_seals,
)
from src.repositories.audit import record

SYSTEM_ACTOR = "system@scan"
RETRY_ATTEMPTS = 8
# MySQL: 1213 deadlock / 1205 lock wait timeout；PostgreSQL: 40001 / 40P01。
_TRANSIENT = {1213, 1205, "40001", "40P01"}


class ScanNotReady(Exception):
    """运行尚未成功产出复扫清单，或回传会话尚不可用。"""


class PackageConflict(Exception):
    """同一包裹编号被用于不同内容。"""


def _transient(error: OperationalError) -> bool:
    origin = getattr(error, "orig", None)
    codes = {
        getattr(origin, "args", [None])[0] if origin is not None else None,
        getattr(origin, "sqlstate", None),
        getattr(origin, "pgcode", None),
    }
    return bool(codes & _TRANSIENT)


def _retry(wrapped):
    """重放整个事务以化解死锁/锁等待超时；业务写入均可幂等重入。"""
    @wraps(wrapped)
    def runner(*args, **kwargs):
        for attempt in range(RETRY_ATTEMPTS):
            try:
                return wrapped(*args, **kwargs)
            except OperationalError as error:
                if not _transient(error) or attempt == RETRY_ATTEMPTS - 1:
                    raise
                sleep(0.01 * (2 ** attempt))
    return runner


@contextmanager
def _tx():
    """READ COMMITTED 事务：锁定后读到最新提交（规避 REPEATABLE READ 旧快照）。"""
    with engine.connect() as connection:
        connection = connection.execution_options(isolation_level="READ COMMITTED")
        with connection.begin():
            yield connection


def _insert_ignore(connection, table, values: dict, conflict: list[str]) -> None:
    if connection.dialect.name == "postgresql":
        statement = pg_insert(table).values(**values).on_conflict_do_nothing(index_elements=conflict)
    else:
        statement = mysql_insert(table).prefix_with("IGNORE").values(**values)
    connection.execute(statement)


# --------------------------------------------------------------------------- 清单


def derive_manifest(connection, run_id: str) -> tuple[list[dict], str]:
    """从已成功的运行证据推导按清单顺序的底片及其架号。"""
    run = connection.execute(
        select(runs.c.input_id, runs.c.status).where(runs.c.id == run_id)
    ).mappings().first()
    if run is None or run["status"] != Status.SUCCEEDED:
        raise ScanNotReady("运行尚未成功完成")
    evidence = connection.execute(
        select(results.c.evidence, results.c.checksum).where(results.c.run_id == run_id)
    ).mappings().first()
    if evidence is None:
        raise ScanNotReady("运行尚无复扫清单")
    codes = evidence["evidence"]["manifest"]["film_codes"]
    payload = connection.execute(
        select(inputs.c.payload).where(inputs.c.id == run["input_id"])
    ).scalar_one()
    rack_by_code = {film["code"]: film["rack"] for film in payload["films"]}
    films = [{"code": code, "rack": rack_by_code[code]} for code in codes]
    return films, evidence["checksum"]


@_retry
def ensure_session(run_id: str) -> list[dict]:
    """惰性建立回传会话并冻结清单快照，返回按清单顺序的底片。

    幂等且独立提交：并发首个请求不会阻塞入账主事务。
    """
    with _tx() as connection:
        existing = connection.execute(
            select(scan_manifests.c.films).where(scan_manifests.c.run_id == run_id)
        ).scalar_one_or_none()
        if existing is not None:
            return existing
        films, manifest_checksum = derive_manifest(connection, run_id)
        _insert_ignore(connection, scan_manifests, {
            "run_id": run_id, "checksum": manifest_checksum, "films": films, "created_at_ms": now_ms(),
        }, ["run_id"])
        expected: dict[str, int] = {}
        for film in films:
            expected[film["rack"]] = expected.get(film["rack"], 0) + 1
        for rack in sorted(expected):
            _insert_ignore(connection, scan_racks, {
                "run_id": run_id, "rack": rack, "expected": expected[rack],
            }, ["run_id", "rack"])
        _insert_ignore(connection, scan_sessions, {"run_id": run_id}, ["run_id"])
        stored = connection.execute(
            select(scan_manifests.c.films).where(scan_manifests.c.run_id == run_id)
        ).scalar_one_or_none()
        return stored if stored is not None else films


def _session(connection, run_id: str):
    return connection.execute(
        select(scan_sessions).where(scan_sessions.c.run_id == run_id)
    ).mappings().first()


def _sealed(connection, run_id: str) -> bool:
    return connection.execute(
        select(scan_seals.c.run_id).where(scan_seals.c.run_id == run_id)
    ).first() is not None


def _lock_rack(connection, run_id: str, rack: str) -> None:
    connection.execute(
        select(scan_racks.c.run_id).where(
            scan_racks.c.run_id == run_id, scan_racks.c.rack == rack,
        ).with_for_update()
    ).all()


# --------------------------------------------------------------------------- 入账


def _fingerprint(rack: str, reports: list[dict]) -> str:
    normalized = sorted([report["code"], report["outcome"]] for report in reports)
    return checksum({"rack": rack, "films": normalized})


def _package_view(row) -> dict:
    return {
        "package_id": row["client_ref"], "run_id": row["run_id"], "rack": row["rack"],
        "status": row["status"], "reason": row["reason"], "reported": row["reported"],
        "recorded": row["recorded"], "idempotent_replay": True,
    }


def _find_package(connection, run_id: str, client_ref: str):
    return connection.execute(
        select(scan_packages).where(
            scan_packages.c.run_id == run_id, scan_packages.c.client_ref == client_ref,
        )
    ).mappings().first()


def _store_package(connection, run_id, package_ref, rack, fingerprint, reported, recorded,
                   status, reason, actor) -> dict:
    connection.execute(scan_packages.insert().values(
        id=new_id(), run_id=run_id, client_ref=package_ref, fingerprint=fingerprint,
        rack=rack, reported=reported, recorded=recorded, status=status,
        reason=reason, actor=actor, created_at_ms=now_ms(),
    ))
    record(connection, actor, Action.SCAN_PACKAGE, run_id)
    return {
        "package_id": package_ref, "run_id": run_id, "rack": rack, "status": status,
        "reason": reason, "reported": reported, "recorded": recorded, "idempotent_replay": False,
    }


def record_package(run_id: str, package_ref: str, rack: str, reports: list[dict], actor: str) -> dict:
    films = ensure_session(run_id)
    result = _record_once(run_id, package_ref, rack, reports, actor, films)
    if result["status"] == PackageStatus.ACCEPTED and _coverage_complete(run_id):
        # 收齐即封；并发冲突先让 skx 让路，再阻塞兜底。
        if seal(run_id, actor, auto=True, skip_locked=True) is None and _coverage_complete(run_id):
            seal(run_id, actor, auto=True)
    return result


@_retry
def _record_once(run_id, package_ref, rack, reports, actor, films) -> dict:
    fingerprint = _fingerprint(rack, reports)
    rack_by_code = {film["code"]: film["rack"] for film in films}
    manifest_codes = set(rack_by_code)
    with _tx() as connection:
        existing = _find_package(connection, run_id, package_ref)
        if existing is not None:
            if existing["fingerprint"] != fingerprint:
                raise PackageConflict("同一包裹编号已用于不同内容")
            return _package_view(existing)

        if _sealed(connection, run_id):
            return _store_package(
                connection, run_id, package_ref, rack, fingerprint, len(reports), 0,
                PackageStatus.REJECTED, "该运行已封单，不再接收回传", actor,
            )

        # 只锁本架：其他架互不阻塞；封单会按序锁全部架从而与入账串行。
        if rack in rack_by_code.values():
            _lock_rack(connection, run_id, rack)
            # 取得架锁后重查：封单可能已在等待期间完成，绝不能在其后补写。
            if _sealed(connection, run_id):
                return _store_package(
                    connection, run_id, package_ref, rack, fingerprint, len(reports), 0,
                    PackageStatus.REJECTED, "该运行已封单，不再接收回传", actor,
                )
            existing = _find_package(connection, run_id, package_ref)
            if existing is not None:
                if existing["fingerprint"] != fingerprint:
                    raise PackageConflict("同一包裹编号已用于不同内容")
                return _package_view(existing)

        ok, reason, normalized = validate_package(rack, reports, rack_by_code, manifest_codes)
        if not ok:
            return _store_package(
                connection, run_id, package_ref, rack, fingerprint, len(reports), 0,
                PackageStatus.REJECTED, reason, actor,
            )

        recorded = {
            row["code"]: row["outcome"] for row in connection.execute(
                select(scan_films.c.code, scan_films.c.outcome).where(scan_films.c.run_id == run_id)
            ).mappings().all()
        }
        conflicting = sorted(
            code for code, outcome in normalized
            if code in recorded and recorded[code] != outcome
        )
        if conflicting:
            return _store_package(
                connection, run_id, package_ref, rack, fingerprint, len(reports), 0,
                PackageStatus.REJECTED, f"同一底片报出两种成败：{conflicting[0]}", actor,
            )

        package_id = new_id()
        fresh = [(code, outcome) for code, outcome in normalized if code not in recorded]
        try:
            # 存点隔离唯一键冲突：只回滚这次插入，外层事务仍可读。
            with connection.begin_nested():
                connection.execute(scan_packages.insert().values(
                    id=package_id, run_id=run_id, client_ref=package_ref, fingerprint=fingerprint,
                    rack=rack, reported=len(reports), recorded=len(fresh),
                    status=PackageStatus.ACCEPTED, reason=None, actor=actor, created_at_ms=now_ms(),
                ))
        except IntegrityError:
            # 同一包裹编号异架并发：唯一键冲突，按幂等/冲突处理。
            replay = _find_package(connection, run_id, package_ref)
            if replay is not None and replay["fingerprint"] == fingerprint:
                return _package_view(replay)
            raise PackageConflict("同一包裹编号已用于不同内容")
        for code, outcome in fresh:
            connection.execute(scan_films.insert().values(
                run_id=run_id, code=code, rack=rack, outcome=outcome,
                package_id=package_id, created_at_ms=now_ms(),
            ))
        record(connection, actor, Action.SCAN_PACKAGE, run_id)
        return {
            "package_id": package_ref, "run_id": run_id, "rack": rack,
            "status": PackageStatus.ACCEPTED, "reason": None,
            "reported": len(reports), "recorded": len(fresh), "idempotent_replay": False,
        }


# --------------------------------------------------------------------------- 封单


def coverage(run_id: str) -> dict:
    films = ensure_session(run_id)
    with _tx() as connection:
        recorded = set(connection.execute(
            select(scan_films.c.code).where(scan_films.c.run_id == run_id)
        ).scalars().all())
    missing = [film["code"] for film in films if film["code"] not in recorded]
    return {"total": len(films), "recorded": len(films) - len(missing), "missing": missing}


def _coverage_complete(run_id: str) -> bool:
    return not coverage(run_id)["missing"]


def _package_counts(connection, run_id: str) -> dict:
    rows = connection.execute(
        select(scan_packages.c.status, func.count())
        .where(scan_packages.c.run_id == run_id).group_by(scan_packages.c.status)
    ).all()
    counts = {"accepted": 0, "rejected": 0}
    for status, total in rows:
        counts[str(status)] = total
    return counts


def _seal_view(row) -> dict:
    return {
        "sealed": True, "checksum": row["checksum"], "receipt": row["receipt"],
        "sealed_at_ms": row["created_at_ms"], "auto": row["auto"], "actor": row["actor"],
    }


def get_seal(run_id: str):
    with _tx() as connection:
        return connection.execute(
            select(scan_seals).where(scan_seals.c.run_id == run_id)
        ).mappings().first()


def seal(run_id: str, actor: str, auto: bool = False, skip_locked: bool = False):
    """尝试封单，返回回执视图或 None（未收齐 / 并发占用）。"""
    ensure_session(run_id)
    return _seal_once(run_id, actor, auto, skip_locked)


@_retry
def _seal_once(run_id: str, actor: str, auto: bool, skip_locked: bool):
    with _tx() as connection:
        existing = connection.execute(
            select(scan_seals).where(scan_seals.c.run_id == run_id)
        ).mappings().first()
        if existing is not None:
            return _seal_view(existing)

        films = connection.execute(
            select(scan_manifests.c.films).where(scan_manifests.c.run_id == run_id)
        ).scalar_one()

        # 按序锁全部架：等待所有在途入账，随后读到稳定快照。
        lock = select(scan_racks.c.rack).where(
            scan_racks.c.run_id == run_id
        ).order_by(scan_racks.c.rack)
        if skip_locked:
            lock = lock.with_for_update(skip_locked=True)
            racks = connection.execute(lock).scalars().all()
            if len(racks) < len({film["rack"] for film in films}):
                return None  # 有架正在入账，交给补偿或阻塞路径
            for rack in racks:
                connection.execute(
                    select(scan_racks.c.run_id).where(
                        scan_racks.c.run_id == run_id, scan_racks.c.rack == rack,
                    ).with_for_update()
                ).all()
        else:
            for rack in connection.execute(lock).scalars().all():
                connection.execute(
                    select(scan_racks.c.run_id).where(
                        scan_racks.c.run_id == run_id, scan_racks.c.rack == rack,
                    ).with_for_update()
                ).all()

        existing = connection.execute(
            select(scan_seals).where(scan_seals.c.run_id == run_id)
        ).mappings().first()
        if existing is not None:
            return _seal_view(existing)

        recorded_rows = connection.execute(
            select(scan_films.c.code, scan_films.c.outcome).where(scan_films.c.run_id == run_id)
        ).mappings().all()
        recorded = {row["code"]: row["outcome"] for row in recorded_rows}
        if any(film["code"] not in recorded for film in films):
            return None

        manifest_checksum = connection.execute(
            select(scan_manifests.c.checksum).where(scan_manifests.c.run_id == run_id)
        ).scalar_one()
        input_id = connection.execute(
            select(runs.c.input_id).where(runs.c.id == run_id)
        ).scalar_one()
        sealed_at = now_ms()
        receipt = build_receipt(
            run_id=run_id, input_id=input_id, manifest_checksum=manifest_checksum,
            films=films, recorded=[dict(row) for row in recorded_rows],
            package_counts=_package_counts(connection, run_id), sealed_at_ms=sealed_at,
        )
        digest = checksum(receipt)
        connection.execute(scan_seals.insert().values(
            run_id=run_id, checksum=digest, receipt=receipt, actor=actor,
            auto=auto, created_at_ms=sealed_at,
        ))
        record(connection, actor, Action.SCAN_SEAL, run_id)
        return {
            "sealed": True, "checksum": digest, "receipt": receipt,
            "sealed_at_ms": sealed_at, "auto": auto, "actor": actor,
        }


# --------------------------------------------------------------------------- 交班


@_retry
def finish(run_id: str, actor: str) -> dict:
    """扫描班宣布收工：记录交班即可，随后补收缺片并在收齐时封单。"""
    ensure_session(run_id)
    with _tx() as connection:
        session = _session(connection, run_id)
        if session is None:
            raise ScanNotReady("回传会话不可用")
        if session["finished_at_ms"] is None:
            connection.execute(scan_sessions.update().where(
                scan_sessions.c.run_id == run_id,
            ).values(finished_at_ms=now_ms(), finished_by=actor))
            record(connection, actor, Action.SCAN_FINISH, run_id)
    seal(run_id, actor, auto=False)
    return scan_state(run_id)


def receipt(run_id: str) -> dict:
    """读取回执。若已收齐但尚未封单，则就地把单封好（重启后自愈）。"""
    existing = get_seal(run_id)
    if existing is not None:
        return _seal_view(existing)
    sealed = seal(run_id, actor=SYSTEM_ACTOR, auto=True)
    if sealed is not None:
        return sealed
    remaining = coverage(run_id)["missing"]
    raise ScanNotReady(f"清单尚未收齐，暂不能封单；缺 {len(remaining)} 片")


def reconcile_seals() -> int:
    """补偿：把已收齐但未封单的运行封好，供重启或后台循环调用。"""
    with _tx() as connection:
        candidates = connection.execute(
            select(scan_manifests.c.run_id).where(
                scan_manifests.c.run_id.not_in(select(scan_seals.c.run_id))
            )
        ).scalars().all()
    sealed = 0
    for run_id in candidates:
        if _coverage_complete(run_id):
            if seal(run_id, actor=SYSTEM_ACTOR, auto=True, skip_locked=True) is not None:
                sealed += 1
    return sealed


# --------------------------------------------------------------------------- 查询


def scan_state(run_id: str) -> dict:
    ensure_session(run_id)
    with _tx() as connection:
        session = _session(connection, run_id)
        seal_row = connection.execute(
            select(scan_seals.c.checksum, scan_seals.c.created_at_ms)
            .where(scan_seals.c.run_id == run_id)
        ).mappings().first()
        packages = _package_counts(connection, run_id)
    state = coverage(run_id)
    return {
        "run_id": run_id,
        "manifest_total": state["total"],
        "recorded_total": state["recorded"],
        "missing": state["missing"],
        "finished": bool(session and session["finished_at_ms"] is not None),
        "finished_at_ms": session["finished_at_ms"] if session else None,
        "sealed": seal_row is not None,
        "seal_checksum": seal_row["checksum"] if seal_row else None,
        "sealed_at_ms": seal_row["created_at_ms"] if seal_row else None,
        "packages": packages,
    }


def package_history(run_id: str, limit: int, offset: int) -> list[dict]:
    with _tx() as connection:
        rows = connection.execute(
            select(scan_packages.c.client_ref, scan_packages.c.rack, scan_packages.c.status,
                   scan_packages.c.reason, scan_packages.c.reported, scan_packages.c.recorded,
                   scan_packages.c.created_at_ms)
            .where(scan_packages.c.run_id == run_id)
            .order_by(scan_packages.c.created_at_ms, scan_packages.c.client_ref)
            .limit(limit).offset(offset)
        ).mappings().all()
    return [dict(row) for row in rows]
