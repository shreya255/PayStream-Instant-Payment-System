"""Starts PayStream with demo data on a temporary database, for the browser tests."""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
port = int(sys.argv[1])

with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
    os.environ.update(
        DATABASE_URL=f"sqlite:///{Path(folder, 'e2e.db').as_posix()}",
        APP_ENV="development",
        PUBLIC_URL=f"http://localhost:{port}",
        REDIS_URL="",
        EVENT_BUS="memory",
        LLM_PROVIDER="none",
        RECONCILE_INTERVAL_SECONDS="2",
        RECONCILE_BACKOFF_BASE_SECONDS="2",
        BANK_DELAY_SECONDS="4",
        RATE_LIMIT_ENABLED="false",
    )
    import uvicorn

    uvicorn.run("app.main:app", port=port, access_log=False, log_level="warning")
