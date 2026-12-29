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
    # Share of ordinary simulated bank calls that hang. Amounts ending in .61 to .64
    # always trigger a fixed scenario instead (see app.services.bank).
    bank_timeout_rate: float = float(os.getenv("BANK_TIMEOUT_RATE", "0"))
    bank_delay_seconds: float = float(os.getenv("BANK_DELAY_SECONDS", "60"))
    bank_outage_seconds: float = float(os.getenv("BANK_OUTAGE_SECONDS", "60"))
    fraud_amount_threshold_cents: int = int(os.getenv("FRAUD_AMOUNT_THRESHOLD_CENTS", "1000000"))
    fraud_velocity_max: int = int(os.getenv("FRAUD_VELOCITY_MAX", "5"))
    fraud_velocity_window_seconds: int = int(os.getenv("FRAUD_VELOCITY_WINDOW_SECONDS", "60"))
    # How often the reconciler looks for payments due a check. 0 turns it off.
    reconcile_interval_seconds: float = float(os.getenv("RECONCILE_INTERVAL_SECONDS", "30"))
    # Checks of one payment back off: base, 2x base, 4x base ... up to the cap.
    reconcile_backoff_base_seconds: float = float(os.getenv("RECONCILE_BACKOFF_BASE_SECONDS", "30"))
    reconcile_backoff_max_seconds: float = float(os.getenv("RECONCILE_BACKOFF_MAX_SECONDS", "3600"))
    # After this many unanswered checks a payment waits for an administrator.
    reconcile_max_attempts: int = int(os.getenv("RECONCILE_MAX_ATTEMPTS", "10"))
    # PENDING or PROCESSING this long means the request that owned it crashed.
    stuck_after_seconds: int = int(os.getenv("STUCK_AFTER_SECONDS", "120"))

    # Events and background work
    event_bus: str = os.getenv("EVENT_BUS", "memory")  # memory or kafka
    kafka_bootstrap_servers: str = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    # Run the background jobs in the API process. Docker Compose turns this off and runs
    # Celery instead.
    run_jobs_in_process: bool = _bool("RUN_JOBS_IN_PROCESS", "true")
    outbox_publish_interval_seconds: float = float(
        os.getenv("OUTBOX_PUBLISH_INTERVAL_SECONDS", "1")
    )
    outbox_max_attempts: int = int(os.getenv("OUTBOX_MAX_ATTEMPTS", "12"))
    consumer_max_attempts: int = int(os.getenv("CONSUMER_MAX_ATTEMPTS", "3"))
    consumer_retry_backoff_seconds: float = float(
        os.getenv("CONSUMER_RETRY_BACKOFF_SECONDS", "0.2")
    )
    dead_letter_max_retries: int = int(os.getenv("DEAD_LETTER_MAX_RETRIES", "5"))

    # Redis. Empty means in-process stand-ins, for a single API process in development.
    redis_url: str = os.getenv("REDIS_URL", "")
    summary_cache_seconds: int = int(os.getenv("SUMMARY_CACHE_SECONDS", "30"))
    rate_limit_enabled: bool = _bool("RATE_LIMIT_ENABLED", "true")

    # Email for notifications, for example Mailpit. Empty means in-app notifications only.
    smtp_host: str = os.getenv("SMTP_HOST", "")
    smtp_port: int = int(os.getenv("SMTP_PORT", "1025"))
    smtp_from: str = os.getenv("SMTP_FROM", "PayStream <no-reply@paystream.example.com>")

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

    def check(self) -> None:
        """Refuses settings that are unsafe outside development. Called on startup."""
        if self.is_development:
            return
        problems = []
        if len(self.jwt_secret) < 32:
            problems.append("JWT_SECRET must be at least 32 characters")
        if self.event_bus not in ("memory", "kafka"):
            problems.append("EVENT_BUS must be memory or kafka")
        if problems:
            raise RuntimeError("; ".join(problems))
        if not self.cookie_secure:
            log.warning("COOKIE_SECURE is off: the refresh cookie can travel over plain HTTP")
        if not self.redis_url:
            log.warning("REDIS_URL is not set: rate limits and sessions are per process")


# Requests allowed per window, by action: (requests, window in seconds).
RATE_LIMITS: dict[str, tuple[int, int]] = {
    "login": (10, 60),
    "register": (5, 600),
    "refresh": (60, 60),
    "payment": (30, 60),
    "top_up": (10, 60),
    "refund": (10, 60),
    "ws_ticket": (30, 60),
}


settings = Settings()
