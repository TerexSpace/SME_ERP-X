from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    nats_url: str
    ledger_url: str
    ml_url: str
    admin_token: str
    db_path: str
    service_name: str = "core-erp"


def load_settings() -> Settings:
    return Settings(
        nats_url=os.getenv("NATS_URL", "nats://nats:4222"),
        ledger_url=os.getenv("LEDGER_URL", "http://ledger:8002"),
        ml_url=os.getenv("ML_URL", "http://ml:8001"),
        admin_token=os.getenv("ADMIN_TOKEN", "devtoken"),
        db_path=os.getenv("DB_PATH", "/tmp/core-erp.sqlite"),
    )

