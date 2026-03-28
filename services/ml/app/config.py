from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    nats_url: str
    admin_token: str
    service_name: str = "ml"


def load_settings() -> Settings:
    return Settings(
        nats_url=os.getenv("NATS_URL", "nats://nats:4222"),
        admin_token=os.getenv("ADMIN_TOKEN", "devtoken"),
    )

