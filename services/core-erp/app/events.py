from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Optional
import uuid


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_event_id() -> str:
    return str(uuid.uuid4())


@dataclass(frozen=True)
class ModeContext:
    ledger_mode: str
    ml_mode: str
    twin_mode: str


def build_event(
    *,
    source: str,
    event_type: str,
    payload: Dict[str, Any],
    run_id: Optional[str],
    modes: ModeContext,
) -> Dict[str, Any]:
    return {
        "event_id": new_event_id(),
        "event_type": event_type,
        "timestamp": utc_now_iso(),
        "source": source,
        "run_id": run_id,
        "modes": {
            "ledger_mode": modes.ledger_mode,
            "ml_mode": modes.ml_mode,
            "twin_mode": modes.twin_mode,
        },
        "payload": payload,
    }


def is_ledger_critical(event_type: str) -> bool:
    return event_type in {"inventory.adjusted", "finance.posted"}

