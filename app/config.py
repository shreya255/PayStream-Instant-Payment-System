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
    # Fraud scoring before settlement (app.services.risk). The score is 0-100: the model
    # blend plus FRAUD_RULE_POINTS for each rule that fires; rules alone without a model.
    fraud_screening_enabled: bool = _bool("FRAUD_SCREENING_ENABLED", "true")
    fraud_model_enabled: bool = _bool("FRAUD_MODEL_ENABLED", "true")
    fraud_model_dir: str = os.getenv("FRAUD_MODEL_DIR", "ml/artifacts/fraud")
    fraud_rule_points: int = int(os.getenv("FRAUD_RULE_POINTS", "40"))
    # Empty means the weights saved with the model.
    fraud_weight_model: str = os.getenv("FRAUD_WEIGHT_MODEL", "")
    fraud_weight_anomaly: str = os.getenv("FRAUD_WEIGHT_ANOMALY", "")
    # Lowest score of each band: low is 0-30, medium 31-60, high 61-80, critical 81-100.
    fraud_band_medium: int = int(os.getenv("FRAUD_BAND_MEDIUM", "31"))
    fraud_band_high: int = int(os.getenv("FRAUD_BAND_HIGH", "61"))
    fraud_band_critical: int = int(os.getenv("FRAUD_BAND_CRITICAL", "81"))
    # What each band does: approve, verify (payer confirms), hold (timed) or review (analyst).
    fraud_action_low: str = os.getenv("FRAUD_ACTION_LOW", "approve")
    fraud_action_medium: str = os.getenv("FRAUD_ACTION_MEDIUM", "verify")
    fraud_action_high: str = os.getenv("FRAUD_ACTION_HIGH", "hold")
    fraud_action_critical: str = os.getenv("FRAUD_ACTION_CRITICAL", "review")
    fraud_verify_minutes: int = int(os.getenv("FRAUD_VERIFY_MINUTES", "10"))
    fraud_hold_minutes: int = int(os.getenv("FRAUD_HOLD_MINUTES", "30"))
    fraud_review_hours: int = int(os.getenv("FRAUD_REVIEW_HOURS", "24"))
    # Key for hashing device fingerprints. Set it outside development so fingerprints
    # stay comparable across restarts and cannot be recomputed by anyone without it.
    device_hash_key: str = os.getenv("DEVICE_HASH_KEY") or "paystream-development-device-key"
    fraud_hold_check_interval_seconds: float = float(
        os.getenv("FRAUD_HOLD_CHECK_INTERVAL_SECONDS", "30")
    )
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

    # The assistant's language model. Free and local by default: Ollama. Any server with an
    # OpenAI-compatible API also works (OPENAI_BASE_URL, OPENAI_API_KEY, OPENAI_MODELS).
    # LLM_PROVIDER=none answers from the data alone, without a model.
    llm_provider: str = os.getenv("LLM_PROVIDER", "ollama")
    ollama_base_url: str = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
    llm_model: str = os.getenv("LLM_MODEL", "qwen2.5:3b")
    openai_base_url: str = os.getenv("OPENAI_BASE_URL", "")
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_models: str = os.getenv("OPENAI_MODELS", "")  # comma-separated
    llm_timeout_seconds: float = float(os.getenv("LLM_TIMEOUT_SECONDS", "90"))
    assistant_history_messages: int = int(os.getenv("ASSISTANT_HISTORY_MESSAGES", "6"))

    # Merchants. Checkout and payment links are built on this address.
    public_url: str = os.getenv("PUBLIC_URL") or "http://localhost:8000"
    # Webhook secrets are derived from this key. Changing it changes every secret.
    webhook_signing_key: str = (
        os.getenv("WEBHOOK_SIGNING_KEY") or "paystream-development-webhook-key"
    )
    webhook_timeout_seconds: float = float(os.getenv("WEBHOOK_TIMEOUT_SECONDS", "8"))
    webhook_delivery_interval_seconds: float = float(
        os.getenv("WEBHOOK_DELIVERY_INTERVAL_SECONDS", "2")
    )
    # Development only: host:port pairs webhooks may reach although they are not public,
    # for example localhost:9000. Refused outside development.
    webhook_local_hosts: tuple[str, ...] = tuple(
        h.strip() for h in os.getenv("WEBHOOK_LOCAL_HOSTS", "").split(",") if h.strip()
    )

    # Monitoring. With a token set, /metrics needs it as a bearer token; outside
    # development /metrics is off without one. An OTLP address turns tracing on.
    metrics_token: str = os.getenv("METRICS_TOKEN", "")
    otlp_endpoint: str = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "")

    # The 0.1 endpoint POST /transfers asks for the PIN too, in X-Transaction-Pin. Turn off
    # only for an old client that can't send it: then an access token alone moves money.
    transfers_require_pin: bool = _bool("TRANSFERS_REQUIRE_PIN", "true")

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
        if not 0 < self.fraud_band_medium < self.fraud_band_high < self.fraud_band_critical <= 100:
            problems.append("FRAUD_BAND_* must rise between 1 and 100")
        actions = {"approve", "verify", "hold", "review"}
        for band in ("low", "medium", "high", "critical"):
            if getattr(self, f"fraud_action_{band}") not in actions:
                problems.append(f"FRAUD_ACTION_{band.upper()} must be one of {sorted(actions)}")
        if self.llm_provider not in ("ollama", "openai", "none"):
            problems.append("LLM_PROVIDER must be ollama, openai or none")
        if self.webhook_local_hosts:
            problems.append("WEBHOOK_LOCAL_HOSTS is for development only")
        if self.webhook_signing_key == "paystream-development-webhook-key":
            problems.append("WEBHOOK_SIGNING_KEY must be set")
        if problems:
            raise RuntimeError("; ".join(problems))
        if not self.cookie_secure:
            log.warning("COOKIE_SECURE is off: the refresh cookie can travel over plain HTTP")
        if not self.redis_url:
            log.warning("REDIS_URL is not set: rate limits and sessions are per process")
        if self.device_hash_key == "paystream-development-device-key":
            log.warning("DEVICE_HASH_KEY is not set: using the development key")


# Requests allowed per window, by action: (requests, window in seconds).
RATE_LIMITS: dict[str, tuple[int, int]] = {
    "login": (10, 60),
    "register": (5, 600),
    "refresh": (60, 60),
    "payment": (30, 60),
    "top_up": (10, 60),
    "refund": (10, 60),
    "ws_ticket": (30, 60),
    "assistant": (20, 60),
    "fraud_decision": (60, 60),
    "checkout": (60, 60),
    "gateway": (300, 60),
    "webhook_config": (30, 60),
}


settings = Settings()
