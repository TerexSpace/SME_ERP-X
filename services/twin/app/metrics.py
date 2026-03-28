from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.responses import Response


TWIN_EVENTS_TOTAL = Counter(
    "twin_events_total",
    "Twin events processed",
    labelnames=("service", "event_type", "mode"),
)

TWIN_PROCESS_SECONDS = Histogram(
    "twin_process_seconds",
    "Time spent processing an event",
    labelnames=("service",),
)


def metrics_response() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

