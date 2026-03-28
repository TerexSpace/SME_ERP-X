from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from nats.aio.client import Client as NATS
from pydantic import BaseModel

from app.config import load_settings
from app.metrics import ML_EVENTS_TOTAL, ML_PROCESS_SECONDS, metrics_response
from app.model import RunState


settings = load_settings()
nats_client = NATS()
state_lock = asyncio.Lock()
states: Dict[str, RunState] = {}

app = FastAPI(title="SME-ERP-X ML", version="0.1.0")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def require_admin(token: Optional[str]) -> None:
    if token != settings.admin_token:
        raise HTTPException(status_code=401, detail="invalid admin token")


def parse_iso_to_bucket(ts: str) -> Optional[int]:
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp())
    except Exception:
        return None


async def process_event(event: Dict[str, Any]) -> None:
    event_type = str(event.get("event_type", ""))
    run_id = str(event.get("run_id") or "default")
    ml_mode = str(event.get("modes", {}).get("ml_mode") or "rules")
    ts = str(event.get("timestamp") or "")

    async with state_lock:
        st = states.get(run_id)
        if st is None or st.ml_mode != ml_mode:
            st = RunState(run_id=run_id, ml_mode=ml_mode)
            states[run_id] = st

        if event_type == "order.created":
            bucket = parse_iso_to_bucket(ts)
            if bucket is not None:
                st.forecasts.add_order(bucket)
        elif event_type == "inventory.adjusted":
            payload = event.get("payload") or {}
            delta = int(payload.get("delta", 0))
            is_anomaly = bool(payload.get("is_synthetic_anomaly", False))
            st.anomalies.observe(delta=delta, is_anomaly=is_anomaly)


async def nats_handler(msg) -> None:
    with ML_PROCESS_SECONDS.labels(service=settings.service_name).time():
        try:
            event = json.loads(msg.data.decode("utf-8"))
        except Exception:
            return
        event_type = str(event.get("event_type", "unknown"))
        ML_EVENTS_TOTAL.labels(service=settings.service_name, event_type=event_type).inc()
        await process_event(event)


@app.on_event("startup")
async def _startup() -> None:
    await nats_client.connect(servers=[settings.nats_url])
    await nats_client.subscribe("erp.events", cb=nats_handler)


@app.on_event("shutdown")
async def _shutdown() -> None:
    if nats_client.is_connected:
        await nats_client.drain()


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {"ok": True, "service": settings.service_name, "time": utc_now_iso()}


@app.get("/metrics")
async def metrics() -> Any:
    return metrics_response()


@app.get("/stats")
async def stats(run_id: Optional[str] = None) -> Dict[str, Any]:
    async with state_lock:
        if run_id is not None:
            st = states.get(run_id)
            if st is None:
                return {"run_id": run_id, "ok": False, "error": "not_found"}
            return {
                "run_id": run_id,
                "ml_mode": st.ml_mode,
                "forecast_mae": st.forecasts.mae(),
                "anomaly_precision": st.anomalies.precision(),
                "anomaly_recall": st.anomalies.recall(),
                "anomaly_f1": st.anomalies.f1(),
                "anomaly_counts": {
                    "tp": st.anomalies.tp,
                    "fp": st.anomalies.fp,
                    "tn": st.anomalies.tn,
                    "fn": st.anomalies.fn,
                },
            }
        return {
            "runs": [
                {
                    "run_id": st.run_id,
                    "ml_mode": st.ml_mode,
                    "forecast_mae": st.forecasts.mae(),
                    "anomaly_f1": st.anomalies.f1(),
                }
                for st in states.values()
            ]
        }


class ResetRequest(BaseModel):
    run_id: Optional[str] = None


@app.post("/admin/reset")
async def admin_reset(
    body: ResetRequest,
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
) -> Dict[str, Any]:
    require_admin(x_admin_token)
    async with state_lock:
        if body.run_id is None:
            states.clear()
        else:
            states.pop(str(body.run_id), None)
    return {"ok": True, "run_id": body.run_id}

