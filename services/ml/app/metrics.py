from __future__ import annotations

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from starlette.responses import Response


ML_EVENTS_TOTAL = Counter(
    "ml_events_total",
    "ML events processed",
    labelnames=("service", "event_type"),
)

ML_PROCESS_SECONDS = Histogram(
    "ml_process_seconds",
    "Time spent processing a message",
    labelnames=("service",),
)


def metrics_response() -> Response:
    return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

