from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, Optional
import uuid

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from nats.aio.client import Client as NATS
from pydantic import BaseModel, Field

from app.config import load_settings
from app import db
from app.events import ModeContext, build_event, is_ledger_critical, utc_now_iso
from app.metrics import PrometheusMiddleware, metrics_response


settings = load_settings()
conn = db.connect(settings.db_path)
nats_client = NATS()
http_client = httpx.AsyncClient(timeout=5.0)

app = FastAPI(title="SME-ERP-X Core ERP", version="0.1.0")
app.add_middleware(PrometheusMiddleware, service_name=settings.service_name)


def require_admin(token: Optional[str]) -> None:
    if token != settings.admin_token:
        raise HTTPException(status_code=401, detail="invalid admin token")


def resolve_modes(
    ledger_mode: Optional[str],
    ml_mode: Optional[str],
    twin_mode: Optional[str],
) -> ModeContext:
    return ModeContext(
        ledger_mode=(ledger_mode or "off").strip(),
        ml_mode=(ml_mode or "rules").strip(),
        twin_mode=(twin_mode or "off").strip(),
    )


async def publish_event(event: Dict[str, Any]) -> None:
    await nats_client.publish("erp.events", json.dumps(event).encode("utf-8"))


async def maybe_audit_to_ledger(event: Dict[str, Any], *, ledger_mode: str) -> Optional[float]:
    if ledger_mode == "off":
        return None
    if ledger_mode == "audit_critical" and not is_ledger_critical(str(event["event_type"])):
        return None

    start = asyncio.get_event_loop().time()
    resp = await http_client.post(
        f"{settings.ledger_url}/append",
        json={"event": event},
        headers={"X-Admin-Token": settings.admin_token},
    )
    resp.raise_for_status()
    elapsed_ms = (asyncio.get_event_loop().time() - start) * 1000.0
    return elapsed_ms


@app.on_event("startup")
async def _startup() -> None:
    await nats_client.connect(servers=[settings.nats_url])


@app.on_event("shutdown")
async def _shutdown() -> None:
    if nats_client.is_connected:
        await nats_client.drain()
    await http_client.aclose()


@app.get("/health")
async def health() -> Dict[str, Any]:
    return {"ok": True, "service": settings.service_name, "time": utc_now_iso()}


@app.get("/metrics")
async def metrics() -> Any:
    return metrics_response()


class OrderCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0, le=1_000_000)
    unit_price: float = Field(gt=0.0)


@app.post("/orders")
async def create_order(
    body: OrderCreate,
    x_run_id: Optional[str] = Header(default=None, alias="X-Run-Id"),
    x_ledger_mode: Optional[str] = Header(default=None, alias="X-Ledger-Mode"),
    x_ml_mode: Optional[str] = Header(default=None, alias="X-ML-Mode"),
    x_twin_mode: Optional[str] = Header(default=None, alias="X-Twin-Mode"),
) -> Dict[str, Any]:
    modes = resolve_modes(x_ledger_mode, x_ml_mode, x_twin_mode)

    order_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO orders(order_id, created_at, sku, quantity, unit_price, run_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (order_id, utc_now_iso(), body.sku, body.quantity, body.unit_price, x_run_id),
    )
    conn.commit()

    event = build_event(
        source=settings.service_name,
        event_type="order.created",
        payload={"order_id": order_id, **body.model_dump()},
        run_id=x_run_id,
        modes=modes,
    )

    await publish_event(event)
    ledger_ms = await maybe_audit_to_ledger(event, ledger_mode=modes.ledger_mode)
    return {"order_id": order_id, "event_id": event["event_id"], "ledger_append_ms": ledger_ms}


class InventoryAdjust(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    delta: int = Field(ge=-1_000_000, le=1_000_000)
    is_synthetic_anomaly: bool = False


@app.post("/inventory/adjust")
async def adjust_inventory(
    body: InventoryAdjust,
    x_run_id: Optional[str] = Header(default=None, alias="X-Run-Id"),
    x_ledger_mode: Optional[str] = Header(default=None, alias="X-Ledger-Mode"),
    x_ml_mode: Optional[str] = Header(default=None, alias="X-ML-Mode"),
    x_twin_mode: Optional[str] = Header(default=None, alias="X-Twin-Mode"),
) -> Dict[str, Any]:
    modes = resolve_modes(x_ledger_mode, x_ml_mode, x_twin_mode)
    new_qty = db.adjust_inventory(conn, body.sku, body.delta)

    event = build_event(
        source=settings.service_name,
        event_type="inventory.adjusted",
        payload={"sku": body.sku, "delta": body.delta, "new_quantity": new_qty, **body.model_dump()},
        run_id=x_run_id,
        modes=modes,
    )
    await publish_event(event)
    ledger_ms = await maybe_audit_to_ledger(event, ledger_mode=modes.ledger_mode)
    return {"sku": body.sku, "new_quantity": new_qty, "event_id": event["event_id"], "ledger_append_ms": ledger_ms}


class PurchaseOrderCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0, le=1_000_000)
    unit_cost: float = Field(gt=0.0)


@app.post("/procurement/purchase-orders")
async def create_purchase_order(
    body: PurchaseOrderCreate,
    x_run_id: Optional[str] = Header(default=None, alias="X-Run-Id"),
    x_ledger_mode: Optional[str] = Header(default=None, alias="X-Ledger-Mode"),
    x_ml_mode: Optional[str] = Header(default=None, alias="X-ML-Mode"),
    x_twin_mode: Optional[str] = Header(default=None, alias="X-Twin-Mode"),
) -> Dict[str, Any]:
    modes = resolve_modes(x_ledger_mode, x_ml_mode, x_twin_mode)
    po_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO purchase_orders(po_id, created_at, sku, quantity, unit_cost, run_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (po_id, utc_now_iso(), body.sku, body.quantity, body.unit_cost, x_run_id),
    )
    conn.commit()

    event = build_event(
        source=settings.service_name,
        event_type="procurement.po_created",
        payload={"po_id": po_id, **body.model_dump()},
        run_id=x_run_id,
        modes=modes,
    )
    await publish_event(event)
    ledger_ms = await maybe_audit_to_ledger(event, ledger_mode=modes.ledger_mode)
    return {"po_id": po_id, "event_id": event["event_id"], "ledger_append_ms": ledger_ms}


class FinancePostingCreate(BaseModel):
    account: str = Field(min_length=1, max_length=64)
    amount: float
    memo: Optional[str] = Field(default=None, max_length=256)


@app.post("/finance/postings")
async def create_finance_posting(
    body: FinancePostingCreate,
    x_run_id: Optional[str] = Header(default=None, alias="X-Run-Id"),
    x_ledger_mode: Optional[str] = Header(default=None, alias="X-Ledger-Mode"),
    x_ml_mode: Optional[str] = Header(default=None, alias="X-ML-Mode"),
    x_twin_mode: Optional[str] = Header(default=None, alias="X-Twin-Mode"),
) -> Dict[str, Any]:
    modes = resolve_modes(x_ledger_mode, x_ml_mode, x_twin_mode)
    posting_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO finance_postings(posting_id, created_at, account, amount, memo, run_id)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (posting_id, utc_now_iso(), body.account, body.amount, body.memo, x_run_id),
    )
    conn.commit()

    event = build_event(
        source=settings.service_name,
        event_type="finance.posted",
        payload={"posting_id": posting_id, **body.model_dump()},
        run_id=x_run_id,
        modes=modes,
    )
    await publish_event(event)
    ledger_ms = await maybe_audit_to_ledger(event, ledger_mode=modes.ledger_mode)
    return {"posting_id": posting_id, "event_id": event["event_id"], "ledger_append_ms": ledger_ms}


@app.get("/stats")
async def stats(x_run_id: Optional[str] = None) -> Dict[str, Any]:
    return {"counts": db.counts(conn, run_id=x_run_id), "inventory": db.inventory_snapshot(conn)}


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


class SeedRequest(BaseModel):
    inventory: Dict[str, int] = Field(default_factory=dict)


@app.post("/admin/seed")
async def admin_seed(
    body: SeedRequest,
    x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token"),
) -> Dict[str, Any]:
    require_admin(x_admin_token)
    for sku, qty in body.inventory.items():
        db.upsert_inventory(conn, str(sku), int(qty))
    return {"ok": True, "inventory": db.inventory_snapshot(conn)}

