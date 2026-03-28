from __future__ import annotations

import hashlib
import json
from typing import Any, Dict


GENESIS_HASH = "0" * 64


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def compute_hash(*parts: str) -> str:
    h = hashlib.sha256()
    for part in parts:
        h.update(part.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


def build_entry(*, idx: int, ts: str, prev_hash: str, event: Dict[str, Any]) -> Dict[str, Any]:
    event_json = canonical_json(event)
    digest = compute_hash(str(idx), ts, prev_hash, event_json)
    return {
        "idx": idx,
        "ts": ts,
        "event_id": str(event.get("event_id", "")),
        "event_type": str(event.get("event_type", "")),
        "run_id": event.get("run_id"),
        "prev_hash": prev_hash,
        "hash": digest,
        "event_json": event_json,
    }

