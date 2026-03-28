from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    nats_url: str
    admin_token: str
    service_name: str = "twin"
    process_delay_ms: float = 2.0


def load_settings() -> Settings:
    return Settings(
        nats_url=os.getenv("NATS_URL", "nats://nats:4222"),
        admin_token=os.getenv("ADMIN_TOKEN", "devtoken"),
        process_delay_ms=float(os.getenv("TWIN_PROCESS_DELAY_MS", "2.0")),
    )

