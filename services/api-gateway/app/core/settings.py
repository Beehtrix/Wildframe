"""Configuration settings for Api Gateway Service."""

from pydantic import model_validator
from pydantic_settings import BaseSettings

from wildframe_compliance.jurisdiction import Jurisdiction
from wildframe_compliance.settings import ComplianceSettingsMixin

DEV_ENVIRONMENTS = {"", "development", "test"}

DEV_DEFAULTS = {
    "REDIS_URL": "redis://localhost:6379",
    "JWT_SECRET_KEY": "dev-secret-key-change-in-production-min-32-bytes",
}

KNOWN_INSECURE_JWT_SECRETS = (
    "dev-secret-key",
    "dev-secret-key-change-in-production",
    "dev-secret-key-change-in-production-min-32-bytes",
    "your-secret-key-change-in-production",
    "secret",
    "changeme",
)


class Settings(ComplianceSettingsMixin, BaseSettings):
    """Application settings."""

    SERVICE_NAME: str = "Api Gateway"
    SERVICE_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"
    JWT_SECRET_KEY: str | None = None
    JWT_ALGORITHM: str = "RS256"
    JWT_JWKS_URL: str = "http://auth-service:8000/.well-known/jwks.json"
    JWT_ISSUER: str = "wildframe-auth"
    JWT_AUDIENCE: str = "wildframe-api"
    JWT_EXPIRATION_MINUTES: int = 15
    REDIS_URL: str | None = None
    # Bound every Redis round trip so a hung Redis cannot hang requests or /ready.
    REDIS_SOCKET_TIMEOUT: float = 2.0
    REDIS_SOCKET_CONNECT_TIMEOUT: float = 2.0
    LOG_LEVEL: str = "INFO"
    SERVER_HOST: str = "0.0.0.0"
    SERVER_PORT: int = 8000
    compliance_jurisdiction: Jurisdiction = Jurisdiction.GLOBAL
    compliance_additional_jurisdictions: list[Jurisdiction] = [
        Jurisdiction.EU,
        Jurisdiction.US,
        Jurisdiction.IN,
    ]
    compliance_dpo_email: str = "dpo@wildframe.com"
    compliance_grievance_officer_email: str = "grievance@wildframe.com"
    compliance_allowed_data_regions: list[str] = ["US", "EU", "IN", "SG"]
    CORS_ALLOWED_ORIGINS: list[str] = [
        "http://localhost:3000",
        "https://localhost:3000",
    ]
    CORS_ALLOW_CREDENTIALS: bool = True
    UPSTREAM_CONNECT_TIMEOUT: float = 5.0
    UPSTREAM_READ_TIMEOUT: float = 30.0
    UPSTREAM_WRITE_TIMEOUT: float = 30.0
    UPSTREAM_POOL_TIMEOUT: float = 5.0
    UPSTREAM_MAX_CONNECTIONS: int = 100
    UPSTREAM_MAX_KEEPALIVE: int = 20
    UPSTREAM_MAX_RETRIES: int = 2
    UPSTREAM_RETRY_BASE_DELAY: float = 0.1
    UPSTREAM_MAX_RETRY_DELAY: float = 0.5
    MAX_REQUEST_BODY_SIZE: int = 5 * 1024 * 1024
    MAX_RESPONSE_BODY_SIZE: int = 10 * 1024 * 1024
    MAX_HEADER_COUNT: int = 100
    MAX_HEADER_FIELD_SIZE: int = 8192
    MAX_HEADER_TOTAL_SIZE: int = 64 * 1024
    GATEWAY_BODY_STREAM_CHUNK_SIZE: int = 64 * 1024
    GATEWAY_GLOBAL_BODY_BUDGET_BYTES: int = 50 * 1024 * 1024
    GATEWAY_MAX_CONCURRENT_BODIES: int = 20
    # Per-service rate limits. These are SUSTAINED counts per 60s window
    # (RateLimiter._window in app/middleware.py), applied per client key: the
    # authenticated JWT `sub` when present, plus the client IP, plus X-Device-Id.
    # They are not burst limits -- the burst ceilings are the
    # RATE_LIMIT_BURST_* settings below, measured over RATE_LIMIT_BURST_WINDOW
    # seconds instead of 60.
    #
    # RATE_LIMIT_AUTH is the tightest bucket on purpose: "auth" is selected by
    # the first path segment, so it covers the entire /auth/* namespace rather
    # than just the login endpoint, and it is the namespace where a transparent
    # proxy must be most conservative. auth-service applies its own
    # endpoint-specific abuse limits on top (app/core/rate_limit.py), so this
    # value is a coarse edge ceiling, not the brute-force defence.
    #
    # The live-stack integration suite is written against this exact value:
    # tests/integration/conftest.py paces to <=3 auth calls per 60s per IP and
    # tests/integration/test_gateway_auth.py asserts the 6th request in a window
    # returns 429. deployments/docker-compose.dev.yml must not override it --
    # a dev-only override that diverges here makes the suite stop exercising the
    # configuration that actually ships.
    RATE_LIMIT_AUTH: int = 5
    RATE_LIMIT_SEARCH: int = 100
    RATE_LIMIT_UPLOAD_CREATE: int = 100
    RATE_LIMIT_UPLOAD_FINALIZE: int = 60
    RATE_LIMIT_REINDEX: int = 20
    RATE_LIMIT_DEFAULT: int = 1000
    RATE_LIMIT_BURST_WINDOW: int = 10
    # DEPRECATED: this no longer means a concurrency window. Leases are now
    # released explicitly, so its only remaining use was deriving a lease TTL,
    # which made the name actively misleading -- an operator tuning 5 -> 30
    # expecting a 30s window instead got a 360s lease TTL and nothing else.
    # Kept so an existing deployment setting keeps working; see
    # RATE_LIMIT_LEASE_TTL_SECONDS for the name that describes what it does.
    RATE_LIMIT_CONCURRENCY_WINDOW: int = 5
    #: Seconds a concurrency lease is held before the broker expires it. Must
    #: comfortably exceed the longest finalize step, or a slow release leaks a
    #: lease and the caller locks out until expiry.
    RATE_LIMIT_LEASE_TTL_SECONDS: int = 60
    # KNOWN LIMITATION (not changed here, deliberately -- see the note below).
    # A burst ceiling is only reachable when it is TIGHTER than the sustained
    # rate implies over the burst window. For "auth" the sustained limit is
    # 5/60s but RATE_LIMIT_BURST_AUTH allows 10 per 10s, and the sustained
    # check runs first (RateLimiter._check_dual), rejecting the 6th request in
    # the same 60s. The burst branch can therefore never be the one to reject an
    # auth request: it is unreachable configuration, and 10/10s is not a
    # meaningful "5 per minute with a burst allowance".
    #
    # This is left as-is because changing it alters the shipped security
    # posture and the live-stack suite asserts the sustained 5/60s boundary. It
    # needs a deliberate decision: either lower RATE_LIMIT_BURST_AUTH to a value
    # below the sustained rate so the burst branch can actually fire, or raise
    # RATE_LIMIT_AUTH until the burst ceiling is the binding constraint. Note
    # that the removed dev override of 60/min had accidentally made the burst
    # branch reachable in the dev stack only.
    RATE_LIMIT_BURST_AUTH: int = 10
    RATE_LIMIT_BURST_SEARCH: int = 20
    RATE_LIMIT_BURST_UPLOAD_CREATE: int = 10
    RATE_LIMIT_BURST_UPLOAD_FINALIZE: int = 10
    RATE_LIMIT_BURST_REINDEX: int = 5
    RATE_LIMIT_BURST_DEFAULT: int = 50
    RATE_LIMIT_CONCURRENCY_AUTH: int = 5
    RATE_LIMIT_CONCURRENCY_SEARCH: int = 5
    RATE_LIMIT_CONCURRENCY_UPLOAD_CREATE: int = 3
    RATE_LIMIT_CONCURRENCY_UPLOAD_FINALIZE: int = 2
    RATE_LIMIT_CONCURRENCY_REINDEX: int = 2
    RATE_LIMIT_CONCURRENCY_DEFAULT: int = 20
    TRUST_PROXY: bool = False
    TRUSTED_PROXIES: str = ""
    METRICS_TOKEN: str = ""

    @model_validator(mode="before")
    @classmethod
    def _apply_development_defaults(cls, values: dict) -> dict:
        environment = values.get("ENVIRONMENT") or ""
        if environment in DEV_ENVIRONMENTS:
            for key, value in DEV_DEFAULTS.items():
                values.setdefault(key, value)
        return values

    @model_validator(mode="after")
    def validate_production_secrets(self) -> "Settings":
        if self.ENVIRONMENT in DEV_ENVIRONMENTS:
            return self
        if self.REDIS_URL is None:
            raise ValueError(
                "REDIS_URL must be set explicitly when ENVIRONMENT is not development."
            )
        unsafe_cors = self.CORS_ALLOW_CREDENTIALS and (
            "*" in self.CORS_ALLOWED_ORIGINS or not self.CORS_ALLOWED_ORIGINS
        )
        if unsafe_cors:
            raise ValueError(
                "CORS_ALLOWED_ORIGINS must be an explicit origin list in production; "
                "be an explicit origin list in production (wildcard origins with "
                "credentials are rejected). "
            )
        return self

    class Config:
        env_file = ".env"


settings = Settings()
