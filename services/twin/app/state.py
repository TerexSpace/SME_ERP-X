from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


def quantile(values: List[float], q: float) -> Optional[float]:
    if not values:
        return None
    s = sorted(values)
    idx = int(round((len(s) - 1) * q))
    return float(s[max(0, min(idx, len(s) - 1))])


@dataclass
class RunState:
    run_id: str
    processed: int = 0
    ignored: int = 0
    inventory: Dict[str, int] = field(default_factory=dict)
    event_lag_seconds: List[float] = field(default_factory=list)
    sync_delay_seconds: List[float] = field(default_factory=list)

    def record(self, *, lag_s: float, sync_delay_s: float) -> None:
        self.processed += 1
        self.event_lag_seconds.append(float(lag_s))
        self.sync_delay_seconds.append(float(sync_delay_s))

    def record_ignored(self) -> None:
        self.ignored += 1

    def stats(self) -> Dict[str, Optional[float]]:
        avg_lag = (
            sum(self.event_lag_seconds) / float(len(self.event_lag_seconds))
            if self.event_lag_seconds
            else None
        )
        avg_sync = (
            sum(self.sync_delay_seconds) / float(len(self.sync_delay_seconds))
            if self.sync_delay_seconds
            else None
        )
        p95_lag = quantile(self.event_lag_seconds, 0.95)
        p95_sync = quantile(self.sync_delay_seconds, 0.95)
        return {
            "processed_events": float(self.processed),
            "ignored_events": float(self.ignored),
            "avg_event_lag_ms": (avg_lag * 1000.0) if avg_lag is not None else None,
            "p95_event_lag_ms": (p95_lag * 1000.0) if p95_lag is not None else None,
            "avg_sync_delay_ms": (avg_sync * 1000.0) if avg_sync is not None else None,
            "p95_sync_delay_ms": (p95_sync * 1000.0) if p95_sync is not None else None,
        }

