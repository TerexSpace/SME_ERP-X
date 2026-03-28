from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel

from app.config import load_settings
from app import db
from app.ledger import GENESIS_HASH, build_entry, compute_hash
from app.metrics import LEDGER_APPEND_SECONDS, LEDGER_APPENDS_TOTAL, Timer, metrics_response


settings = load_settings()
conn = db.connect(settings.db_path)

app = FastAPI(title="SME-ERP-X Ledger", version="0.1.0")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def require_admin(token: Optional[str]) -> None:
    if token != settings.admin_token:
        raise HTTPException(status_code=401, detail="invalid admin token")


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {"ok": True, "service": settings.service_name, "time": utc_now_iso()}


@app.get("/metrics")
async def metrics() -> Any:
    return metrics_response()


class AppendRequest(BaseModel):
    event: Dict[str, Any]


@app.post("/append")
async def append(
    body: AppendRequest,
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
) -> Dict[str, Any]:
    require_admin(x_admin_token)
    timer = Timer()
    last = db.last_entry(conn)
    prev_hash = str(last["hash"]) if last else GENESIS_HASH
    next_idx = int(last["idx"]) + 1 if last else 1
    entry = build_entry(idx=next_idx, ts=utc_now_iso(), prev_hash=prev_hash, event=body.event)
    db.insert_entry(conn, entry)
    elapsed = timer.elapsed()
    LEDGER_APPEND_SECONDS.labels(service=settings.service_name).observe(elapsed)
    LEDGER_APPENDS_TOTAL.labels(service=settings.service_name).inc()
    return {"ok": True, "idx": entry["idx"], "hash": entry["hash"], "append_seconds": elapsed}


@app.get("/stats")
async def stats(run_id: Optional[str] = None) -> Dict[str, Any]:
    return db.stats(conn, run_id=run_id)


@app.post("/admin/reset")
async def admin_reset(
    request: Request,
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
) -> Dict[str, Any]:
    require_admin(x_admin_token)
    payload = await request.json()
    run_id = payload.get("run_id")
    db.reset(conn)
    return {"ok": True, "run_id": run_id}


@app.get("/verify")
async def verify() -> Dict[str, Any]:
    expected_prev = GENESIS_HASH
    last_idx: Optional[int] = None
    for row in db.iter_entries(conn):
        idx = int(row["idx"])
        ts = str(row["ts"])
        event_json = str(row["event_json"])
        recomputed = compute_hash(str(idx), ts, expected_prev, event_json)
        if str(row["prev_hash"]) != expected_prev:
            return {
                "ok": False,
                "error": "prev_hash_mismatch",
                "idx": idx,
                "expected_prev_hash": expected_prev,
                "actual_prev_hash": str(row["prev_hash"]),
            }
        if str(row["hash"]) != recomputed:
            return {
                "ok": False,
                "error": "hash_mismatch",
                "idx": idx,
                "expected_hash": recomputed,
                "actual_hash": str(row["hash"]),
            }
        expected_prev = str(row["hash"])
        last_idx = idx

    return {"ok": True, "entries_verified": last_idx or 0}

