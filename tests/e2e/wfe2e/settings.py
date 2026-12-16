"""Settings from the environment. Defaults target the host stack (scripts/e2e-hoststack.sh).

Pointing the suite at another stack (the compose stack in CI, a remote one) is done
with these variables only; no test hard-codes a host or port.
"""

from __future__ import annotations

import os
import ssl
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]

# service key -> database name (infrastructure/database/init-databases.sql)
SERVICE_DATABASES: dict[str, str] = {
    "auth": "auth_db",
    "user": "users_db",
    "content": "content_db",
    "streaming": "streaming_db",
    "search": "search_db",
    "recommendation": "recommendation_db",
    "billing": "billing_db",
    "analytics": "analytics_db",
    "notification": "notification_db",
    "media": "media_db",
    "admin": "admin_db",
    "creators": "creators_db",
    "moderation": "moderation_db",
    "uploads": "uploads_db",
}


def _env(name: str, default: str) -> str:
    """Env var with a default. An explicitly EMPTY value is kept (it means "disabled")."""
    return os.environ.get(name, default)


def _tls_verify() -> bool | ssl.SSLContext:
    """TLS handling for the gateway.

    1. E2E_TLS_VERIFY=0            -> no verification (explicit, loud opt-out)
    2. E2E_CA_BUNDLE=/path/ca.pem  -> verify against that bundle
    3. the repo's dev cert exists  -> verify against it (it is self-signed, so it is its own CA;
       its SANs cover localhost and 127.0.0.1)
    4. otherwise                   -> the system trust store
    """
    if _env("E2E_TLS_VERIFY", "1").lower() in ("0", "false", "no"):
        return False
    bundle = os.environ.get("E2E_CA_BUNDLE")
    if bundle:
        return ssl.create_default_context(cafile=bundle)
    dev_cert = REPO_ROOT / "apps" / "web" / "certificates" / "localhost.pem"
    return ssl.create_default_context(cafile=str(dev_cert)) if dev_cert.is_file() else True


@dataclass(frozen=True)
class Settings:
    base_url: str = field(
        default_factory=lambda: _env("E2E_BASE_URL", "https://localhost:8000").rstrip("/")
    )
    tls_verify: bool | ssl.SSLContext = field(default_factory=_tls_verify)
    request_timeout: float = field(default_factory=lambda: float(_env("E2E_REQUEST_TIMEOUT", "30")))
    # default budget for one asynchronous hop (Kafka consumer, ES refresh)
    hop_timeout: float = field(default_factory=lambda: float(_env("E2E_HOP_TIMEOUT", "30")))
    es_url: str = field(
        default_factory=lambda: _env("E2E_ES_URL", "http://127.0.0.1:9200").rstrip("/")
    )
    # empty string = Mailpit is not part of this stack (helpers then fail loudly if used)
    mailpit_url: str = field(
        default_factory=lambda: _env("E2E_MAILPIT_URL", "http://127.0.0.1:8025").rstrip("/")
    )
    kafka_bootstrap: str = field(
        default_factory=lambda: _env("E2E_KAFKA_BOOTSTRAP", "localhost:9092")
    )
    # where the host stack writes service logs (used to enrich wait_until failures); optional
    log_dir: str = field(
        default_factory=lambda: _env("E2E_LOG_DIR", str(REPO_ROOT / ".e2e-stack" / "logs"))
    )
    pg_host: str = field(default_factory=lambda: _env("E2E_PG_HOST", "127.0.0.1"))
    pg_port: str = field(default_factory=lambda: _env("E2E_PG_PORT", "55432"))
    pg_user: str = field(default_factory=lambda: _env("E2E_PG_USER", "wildframe"))
    # databases allowed to be EMPTY at preflight (their schema bootstrap is broken on main)
    # TODO(f1): billing's payout_ledger model is declared twice so its tables are never created;
    # remove "billing" from this default when that is fixed.
    known_empty_dbs: tuple = field(
        default_factory=lambda: tuple(
            x for x in _env("E2E_KNOWN_EMPTY_DBS", "billing").split(",") if x
        )
    )
    pg_password: str = field(
        default_factory=lambda: _env("E2E_PG_PASSWORD", "wildframe_dev_password")
    )

    def db_dsn(self, service: str) -> str:
        """DSN for a service's database; E2E_DB_DSN_<SERVICE> (upper case) overrides the default."""
        key = service.lower()
        if key not in SERVICE_DATABASES:
            raise KeyError(f"unknown service {service!r}; known: {sorted(SERVICE_DATABASES)}")
        override = os.environ.get(f"E2E_DB_DSN_{key.upper()}")
        if override:
            return override
        return (
            f"postgresql://{self.pg_user}:{self.pg_password}@{self.pg_host}:{self.pg_port}"
            f"/{SERVICE_DATABASES[key]}"
        )

    def describe(self) -> str:
        tls = (
            "off"
            if self.tls_verify is False
            else ("custom CA" if isinstance(self.tls_verify, ssl.SSLContext) else "system")
        )
        return (
            f"gateway={self.base_url} tls_verify={tls} pg={self.pg_host}:{self.pg_port} "
            f"es={self.es_url} mailpit={self.mailpit_url or '(disabled)'} kafka={self.kafka_bootstrap}"
        )


SETTINGS = Settings()
