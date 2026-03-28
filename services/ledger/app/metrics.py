from __future__ import annotations

import time
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.responses import Response


LEDGER_APPEND_SECONDS = Histogram(
    "ledger_append_seconds",
    "Time spent appending ledger entries",
    labelnames=("service",),
)

LEDGER_APPENDS_TOTAL = Counter(
    "ledger_appends_total",
    "Number of ledger appends",
    labelnames=("service",),
)


def metrics_response() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)


class Timer:
    def __init__(self):
        self._start = time.perf_counter()

    def elapsed(self) -> float:
        return time.perf_counter() - self._start

