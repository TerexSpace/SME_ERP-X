from __future__ import annotations

from pathlib import Path
import sys


SERVICE_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVICE_ROOT))

from app.ledger import GENESIS_HASH, build_entry, canonical_json, compute_hash  # noqa: E402


def test_canonical_json_is_stable() -> None:
    data = {"b": 2, "a": 1}
    assert canonical_json(data) == '{"a":1,"b":2}'


def test_hash_chain_is_consistent() -> None:
    ts1 = "2025-01-01T00:00:00+00:00"
    ts2 = "2025-01-01T00:00:01+00:00"
    event1 = {"event_id": "e1", "event_type": "x", "timestamp": ts1, "run_id": "r1", "payload": {"k": 1}}
    event2 = {"event_id": "e2", "event_type": "y", "timestamp": ts2, "run_id": "r1", "payload": {"k": 2}}

    e1 = build_entry(idx=1, ts=ts1, prev_hash=GENESIS_HASH, event=event1)
    expected_hash1 = compute_hash(str(1), ts1, GENESIS_HASH, canonical_json(event1))
    assert e1["hash"] == expected_hash1
    assert e1["prev_hash"] == GENESIS_HASH

    e2 = build_entry(idx=2, ts=ts2, prev_hash=e1["hash"], event=event2)
    expected_hash2 = compute_hash(str(2), ts2, e1["hash"], canonical_json(event2))
    assert e2["hash"] == expected_hash2
    assert e2["prev_hash"] == e1["hash"]

