from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import FastAPI, Header, HTTPException
from nats.aio.client import Client as NATS
from pydantic import BaseModel

from app.config import load_settings
from app.metrics import TWIN_EVENTS_TOTAL, TWIN_PROCESS_SECONDS, metrics_response
from app.state import RunState


settings = load_settings()
nats_client = NATS()
queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=50_000)
states: Dict[str, RunState] = {}
state_lock = asyncio.Lock()
processor_task: Optional[asyncio.Task] = None

app = FastAPI(title="SME-ERP-X Twin", version="0.1.0")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def require_admin(token: Optional[str]) -> None:
    if token != settings.admin_token:
        raise HTTPException(status_code=401, detail="invalid admin token")


def parse_event_ts(ts: str) -> Optional[float]:
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return float(dt.timestamp())
    except Exception:
        return None


async def enqueue_event(raw: Dict[str, Any]) -> None:
    raw["__ingest_time"] = time.time()
    try:
        queue.put_nowait(raw)
    except asyncio.QueueFull:
        return


async def nats_handler(msg) -> None:
    try:
        event = json.loads(msg.data.decode("utf-8"))
    except Exception:
        return
    await enqueue_event(event)


async def process_loop() -> None:
    while True:
        event = await queue.get()
        try:
            event_type = str(event.get("event_type", "unknown"))
            run_id = str(event.get("run_id") or "default")
            twin_mode = str(event.get("modes", {}).get("twin_mode") or "off")

            with TWIN_PROCESS_SECONDS.labels(service=settings.service_name).time():
                async with state_lock:
                    st = states.get(run_id)
                    if st is None:
                        st = RunState(run_id=run_id)
                        states[run_id] = st

                if twin_mode != "des":
                    async with state_lock:
                        st.record_ignored()
                    TWIN_EVENTS_TOTAL.labels(
                        service=settings.service_name, event_type=event_type, mode="ignored"
                    ).inc()
                    continue

                await asyncio.sleep(settings.process_delay_ms / 1000.0)
                processed_time = time.time()
                ingest_time = float(event.get("__ingest_time") or processed_time)
                event_ts = parse_event_ts(str(event.get("timestamp") or "")) or processed_time

                lag_s = processed_time - event_ts
                sync_delay_s = processed_time - ingest_time

                payload = event.get("payload") or {}
                if event_type == "inventory.adjusted":
                    sku = str(payload.get("sku") or "")
                    new_qty = int(payload.get("new_quantity", 0))
                    async with state_lock:
                        st.inventory[sku] = new_qty

                async with state_lock:
                    st.record(lag_s=lag_s, sync_delay_s=sync_delay_s)

                TWIN_EVENTS_TOTAL.labels(service=settings.service_name, event_type=event_type, mode="des").inc()
        finally:
            queue.task_done()


@app.on_event("startup")
async def _startup() -> None:
    global processor_task
    await nats_client.connect(servers=[settings.nats_url])
    await nats_client.subscribe("erp.events", cb=nats_handler)
    processor_task = asyncio.create_task(process_loop())


@app.on_event("shutdown")
async def _shutdown() -> None:
    global processor_task
    if processor_task is not None:
        processor_task.cancel()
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
                return {"ok": False, "error": "not_found", "run_id": run_id}
            return {"ok": True, "run_id": run_id, "inventory": st.inventory, "stats": st.stats()}
        return {"runs": [{"run_id": st.run_id, "stats": st.stats()} for st in states.values()]}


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
