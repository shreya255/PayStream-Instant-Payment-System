import os
from dataclasses import dataclass


@dataclass
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./paystream.db")
    settlement_timeout_seconds: float = float(os.getenv("SETTLEMENT_TIMEOUT_SECONDS", "2"))
    settlement_max_attempts: int = int(os.getenv("SETTLEMENT_MAX_ATTEMPTS", "3"))
    settlement_backoff_seconds: float = float(os.getenv("SETTLEMENT_BACKOFF_SECONDS", "0.5"))
    bank_timeout_rate: float = float(os.getenv("BANK_TIMEOUT_RATE", "0.1"))
    fraud_amount_threshold_cents: int = int(os.getenv("FRAUD_AMOUNT_THRESHOLD_CENTS", "1000000"))
    fraud_velocity_max: int = int(os.getenv("FRAUD_VELOCITY_MAX", "5"))
    fraud_velocity_window_seconds: int = int(os.getenv("FRAUD_VELOCITY_WINDOW_SECONDS", "60"))


settings = Settings()
