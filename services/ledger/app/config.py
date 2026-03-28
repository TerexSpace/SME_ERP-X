from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    admin_token: str
    db_path: str
    service_name: str = "ledger"


def load_settings() -> Settings:
    return Settings(
        admin_token=os.getenv("ADMIN_TOKEN", "devtoken"),
        db_path=os.getenv("LEDGER_DB_PATH", "/tmp/ledger.sqlite"),
    )

