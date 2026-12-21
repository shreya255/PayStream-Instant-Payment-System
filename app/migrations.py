"""Brings the database schema up to date on startup."""

from pathlib import Path

from alembic.config import Config
from sqlalchemy import Engine, inspect

from alembic import command

BASELINE = "0001"
_ROOT = Path(__file__).resolve().parent.parent


def alembic_config() -> Config:
    cfg = Config(str(_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(_ROOT / "alembic"))
    return cfg


def run_migrations(engine: Engine) -> None:
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        if "accounts" in tables and "alembic_version" not in tables:
            # Created by PayStream 0.1, before migrations: it already matches the baseline.
            command.stamp(cfg, BASELINE)
        command.upgrade(cfg, "head")
