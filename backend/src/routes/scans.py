from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query

from src.repositories.runs import get_run
from src.repositories.scans import (
    PackageConflict, ScanNotReady, finish, package_history, receipt, record_package, scan_state,
)
from src.schemas.scans import PackageCreate
from src.security.access import Actor, actor, can_write


router = APIRouter(prefix="/api/runs/{run_id}/scan", tags=["scan"])


def _require_ready(run_id: UUID) -> tuple[str, dict]:
    run = get_run(str(run_id))
    if run is None:
        raise HTTPException(404, "Run not found")
    if run["status"] != "succeeded":
        raise HTTPException(409, "Scan intake is available after successful execution")
    return str(run_id), run


@router.get("", dependencies=[Depends(actor)])
def state(run_id: UUID):
    key, _run = _require_ready(run_id)
    return scan_state(key)


@router.get("/manifest", dependencies=[Depends(actor)])
def manifest(run_id: UUID):
    key, run = _require_ready(run_id)
    evidence = run["evidence"]["manifest"]
    return {
        "run_id": key,
        "films": evidence["film_codes"],
        "counts_by_rack": evidence["counts_by_rack"],
        "total": evidence["total"],
        "checksum": run["checksum"],
    }


@router.get("/packages", dependencies=[Depends(actor)])
def packages(run_id: UUID, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0)):
    key, _run = _require_ready(run_id)
    return {"items": package_history(key, limit, offset), "limit": limit, "offset": offset}


@router.post("/packages", status_code=201)
def submit_package(run_id: UUID, body: PackageCreate, current: Actor = Depends(can_write)):
    key, _run = _require_ready(run_id)
    reports = [{"code": film.code, "outcome": film.outcome} for film in body.films]
    try:
        return record_package(key, body.package_id, body.rack, reports, current.email)
    except PackageConflict as error:
        raise HTTPException(409, str(error)) from error
    except ScanNotReady as error:
        raise HTTPException(409, str(error)) from error


@router.post("/finish")
def announce_finish(run_id: UUID, current: Actor = Depends(can_write)):
    key, _run = _require_ready(run_id)
    try:
        return finish(key, current.email)
    except ScanNotReady as error:
        raise HTTPException(409, str(error)) from error


@router.get("/receipt", dependencies=[Depends(actor)])
def sealed_receipt(run_id: UUID):
    key, _run = _require_ready(run_id)
    try:
        return receipt(key)
    except ScanNotReady as error:
        raise HTTPException(409, str(error)) from error
