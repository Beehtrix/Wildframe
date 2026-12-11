"""Configuration settings for the Moderation Service."""

from pydantic import model_validator
from pydantic_settings import BaseSettings

from wildframe_compliance.jurisdiction import Jurisdiction
from wildframe_compliance.settings import ComplianceSettingsMixin

DEV_ENVIRONMENTS = {"", "development", "test"}

DEV_DEFAULTS = {
    "DATABASE_URL": "postgresql+asyncpg://postgres:password@localhost:5432/moderation_db",
    "REDIS_URL": "redis://localhost:6379",
    "JWT_SECRET_KEY": "dev-secret-key-change-in-production-min-32-bytes",
    "KAFKA_BOOTSTRAP_SERVERS": "localhost:9092",
}

KNOWN_INSECURE_DB_CREDENTIALS = (
    "wildframe:password",
    "wildframe:wildframe_dev_password",
    "postgres:password",
)
KNOWN_INSECURE_JWT_SECRETS = (
    "dev-secret-key",
    "dev-secret-key-change-in-production",
    "dev-secret-key-change-in-production-min-32-bytes",
    "your-secret-key-change-in-production",
    "secret",
    "changeme",
)


class Settings(ComplianceSettingsMixin, BaseSettings):
    ADMIN_ROLE_VERSION: int = 0
    """Application settings.

    Twelve-factor: every value has a safe dev default and is overridable via
    environment variable (or a ``.env`` file loaded by pydantic-settings).
    """

    SERVICE_NAME: str = "Moderation"
    SERVICE_VERSION: str = "1.0.0"
    ENVIRONMENT: str = "development"
    DATABASE_URL: str | None = None
    JWT_SECRET_KEY: str | None = None
    JWT_ALGORITHM: str = "RS256"
    JWT_JWKS_URL: str = "http://auth-service:8000/.well-known/jwks.json"
    JWT_EXPIRATION_MINUTES: int = 15
    JWT_AUDIENCE: str = "wildframe-api"
    JWT_ISSUER: str = "wildframe-auth"
    AUTH_SERVICE_URL: str = "http://auth-service:8000"

    # Redis
    REDIS_URL: str | None = None
    # Bound every Redis round trip so a hung Redis cannot hang requests or /ready.
    REDIS_SOCKET_TIMEOUT: float = 2.0
    REDIS_SOCKET_CONNECT_TIMEOUT: float = 2.0
    # content-service is the authority for who owns a piece of content. Strikes
    # are issued against that resolved identity, never a request-body field.
    # Set to http://content-service:8003 inside the docker network.
    CONTENT_SERVICE_URL: str = "http://content-service:8003"
    CONTENT_SERVICE_TIMEOUT_SECONDS: float = 3.0
    CONTENT_SERVICE_MAX_CONNECTIONS: int = 10

    # Logging
    LOG_LEVEL: str = "INFO"
    CORS_ALLOWED_ORIGINS: list[str] = [
        "http://localhost:3000",
        "https://localhost:3000",
    ]
    CORS_ALLOW_CREDENTIALS: bool = True
    STRIKES_BEFORE_SUSPENSION: int = 3
    STRIKE_EXPIRES_DAYS: int = 90
    SERVER_HOST: str = "0.0.0.0"
    SERVER_PORT: int = 8013
    compliance_jurisdiction: Jurisdiction = Jurisdiction.GLOBAL
    compliance_additional_jurisdictions: list[Jurisdiction] = [
        Jurisdiction.EU,
        Jurisdiction.US,
        Jurisdiction.IN,
    ]
    compliance_dpo_email: str = "dpo@wildframe.com"
    compliance_grievance_officer_email: str = "grievance@wildframe.com"
    compliance_allowed_data_regions: list[str] = ["US", "EU", "IN", "SG"]
    EVENT_PUBLISHER: str = "memory"
    KAFKA_BOOTSTRAP_SERVERS: str | None = None
    OUTBOX_BATCH_SIZE: int = 100
    # A drain's claim on an outbox row expires after this long, so a crashed
    # drain's rows are re-claimed (#1145). A drain publishes for at most half
    # of it (each publish is bounded by the time left) and hands back the rest.
    OUTBOX_CLAIM_TTL_SECONDS: int = 300
    OUTBOX_POLL_INTERVAL_SECONDS: int = 5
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
        # Every check below is ``not ...strip()`` rather than ``is None``: a
        # blank or whitespace-only value passes ``is None`` and then sails on
        # through the rest of the guard. A 40-space JWT_SECRET_KEY was neither
        # ``None`` nor in the insecure list nor too short, so production booted
        # signing tokens with a key made of nothing but spaces. Same policy as
        # the billing-service guard (#871).
        if self.DATABASE_URL is None or not self.DATABASE_URL.strip():
            raise ValueError(
                "DATABASE_URL must be set explicitly when ENVIRONMENT is not development."
            )
        if any(credential in self.DATABASE_URL for credential in KNOWN_INSECURE_DB_CREDENTIALS):
            raise ValueError("DATABASE_URL must not use known default credentials.")
        if self.REDIS_URL is None or not self.REDIS_URL.strip():
            raise ValueError(
                "REDIS_URL must be set explicitly when ENVIRONMENT is not development."
            )
        if self.JWT_SECRET_KEY is None or not self.JWT_SECRET_KEY.strip():
            raise ValueError(
                "JWT_SECRET_KEY must be set to a strong random value when ENVIRONMENT is not development."
            )
        if self.JWT_SECRET_KEY in KNOWN_INSECURE_JWT_SECRETS:
            raise ValueError(
                "JWT_SECRET_KEY must be set to a strong random value when ENVIRONMENT is not development."
            )
        if len(self.JWT_SECRET_KEY) < 32:
            raise ValueError(
                "JWT_SECRET_KEY must be at least 32 characters long when ENVIRONMENT is not development."
            )
        if self.KAFKA_BOOTSTRAP_SERVERS is None or not self.KAFKA_BOOTSTRAP_SERVERS.strip():
            raise ValueError(
                "KAFKA_BOOTSTRAP_SERVERS must be set explicitly when ENVIRONMENT is not development."
            )
        return self

    class Config:
        env_file = ".env"


settings = Settings()
