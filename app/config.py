import logging
import os
import secrets
from dataclasses import dataclass, field

log = logging.getLogger("paystream")


def _bool(name: str, default: str) -> bool:
    return os.getenv(name, default).strip().lower() in {"1", "true", "yes", "on"}


def _jwt_secret() -> str:
    secret = os.getenv("JWT_SECRET", "")
    if secret:
        return secret
    if (os.getenv("APP_ENV") or "development") != "development":
        raise RuntimeError("JWT_SECRET must be set outside development")
    # Development only: a per-process secret, so restarting the server signs everyone out.
    log.warning("JWT_SECRET is not set; using a random secret for this run")
    return secrets.token_urlsafe(48)


@dataclass
class Settings:
    app_env: str = os.getenv("APP_ENV") or "development"
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./paystream.db")
    settlement_timeout_seconds: float = float(os.getenv("SETTLEMENT_TIMEOUT_SECONDS", "2"))
    settlement_max_attempts: int = int(os.getenv("SETTLEMENT_MAX_ATTEMPTS", "3"))
    settlement_backoff_seconds: float = float(os.getenv("SETTLEMENT_BACKOFF_SECONDS", "0.5"))
    bank_timeout_rate: float = float(os.getenv("BANK_TIMEOUT_RATE", "0.1"))
    fraud_amount_threshold_cents: int = int(os.getenv("FRAUD_AMOUNT_THRESHOLD_CENTS", "1000000"))
    fraud_velocity_max: int = int(os.getenv("FRAUD_VELOCITY_MAX", "5"))
    fraud_velocity_window_seconds: int = int(os.getenv("FRAUD_VELOCITY_WINDOW_SECONDS", "60"))
    # How often held payments are rechecked with the bank. 0 turns the worker off.
    reconcile_interval_seconds: float = float(os.getenv("RECONCILE_INTERVAL_SECONDS", "30"))

    # Sign-in
    jwt_secret: str = field(default_factory=_jwt_secret)
    access_token_minutes: int = int(os.getenv("ACCESS_TOKEN_MINUTES", "15"))
    refresh_token_days: int = int(os.getenv("REFRESH_TOKEN_DAYS", "7"))
    # Send the refresh cookie over HTTPS only. Off by default for http://localhost development.
    cookie_secure: bool = _bool("COOKIE_SECURE", "false")
    login_max_attempts: int = int(os.getenv("LOGIN_MAX_ATTEMPTS", "5"))
    login_lock_minutes: int = int(os.getenv("LOGIN_LOCK_MINUTES", "15"))
    pin_max_attempts: int = int(os.getenv("PIN_MAX_ATTEMPTS", "5"))
    pin_lock_minutes: int = int(os.getenv("PIN_LOCK_MINUTES", "15"))

    # Demo money
    demo_topup_max_cents: int = int(os.getenv("DEMO_TOPUP_MAX_CENTS", "100000"))
    # Seeds demo users and sample transactions on startup. Development only.
    seed_demo_data: bool = _bool("SEED_DEMO_DATA", "true")
    demo_password: str = os.getenv("DEMO_PASSWORD") or "paystream-demo-1"  # empty = unset

    @property
    def is_development(self) -> bool:
        return self.app_env == "development"


settings = Settings()
