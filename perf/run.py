"""Measures PayStream under load on this computer, on a temporary database.

    .venv\\Scripts\\python perf\\run.py [--users 20] [--seconds 40]

Starts its own server on port 8011, makes 30 people with 60 payments of history each,
runs perf/locustfile.py, prints what it measured, then checks that the ledger still
balances. Rate limits are off (every visitor shares one address); the fraud check,
PIN check and ledger all run as usual. The temporary files are removed afterwards.
"""

import argparse
import csv
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PORT = 8011
PIN = "4821"


def prepare(folder: Path) -> None:
    """Runs in a child process, after the environment points at the temporary database."""
    from app.db import SessionLocal, engine
    from app.migrations import run_migrations
    from app.models import Account, User
    from app.schemas import TransferRequest
    from app.seed import seed
    from app.services import auth, transfers

    class QuickBank:
        def send(self, *_):
            pass

    run_migrations(engine)
    people = []
    with SessionLocal() as db:
        seed(db)
        password, pin = auth.hash_secret("load-test-only"), auth.hash_secret(PIN)
        for i in range(30):
            user = User(
                email=f"load{i}@test.example.com",
                full_name=f"Load {i}",
                password_hash=password,
                pin_hash=pin,
            )
            db.add(user)
            db.flush()
            wallet = Account(
                owner=user.full_name, balance_cents=10_000_000, user_id=user.id, handle=f"load{i}"
            )
            db.add(wallet)
            db.flush()
            people.append((user.id, wallet.id, wallet.handle))
        db.commit()
        for i in range(30 * 60):
            src, dst = people[i % 30], people[(i * 7 + 1 + i // 30) % 30]
            if src == dst:
                continue
            req = TransferRequest(from_account_id=src[1], to_account_id=dst[1], amount_cents=125)
            transfers.submit(db, f"warm-{i}", req, QuickBank(), "History", screen=False)
        out = []
        for user_id, _, handle in people:
            token = auth.create_access_token(db.get(User, user_id))
            out.append({"handle": handle, "token": token, "pin": PIN})
    (folder / "users.json").write_text(json.dumps(out), encoding="utf-8")


def check() -> None:
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import Transaction
    from app.services import ledger

    with SessionLocal() as db:
        report = ledger.verify(db)
        states = dict(
            db.execute(select(Transaction.status, func.count()).group_by(Transaction.status)).all()
        )
    print(f"\nLedger balanced: {report.balanced} ({report.journals} journals). Payments: {states}")


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--users", type=int, default=20)
    args.add_argument("--seconds", type=int, default=40)
    args.add_argument("--prepare", type=Path)
    args.add_argument("--check", action="store_true")
    opt = args.parse_args()
    if opt.prepare:
        return prepare(opt.prepare)
    if opt.check:
        return check()

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        folder = Path(tmp)
        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT),
            "DATABASE_URL": f"sqlite:///{(folder / 'perf.db').as_posix()}",
            "APP_ENV": "development",
            "SEED_DEMO_DATA": "false",
            "JWT_SECRET": "only-for-this-temporary-load-test-database",
            "ACCESS_TOKEN_MINUTES": "60",
            "RATE_LIMIT_ENABLED": "false",
            "REDIS_URL": "",
            "EVENT_BUS": "memory",
            "LLM_PROVIDER": "none",
            "PERF_USERS": str(folder / "users.json"),
        }
        me = [sys.executable, str(Path(__file__).resolve())]
        subprocess.run([*me, "--prepare", str(folder)], env=env, cwd=ROOT, check=True)
        log = open(folder / "server.log", "w")  # noqa: SIM115
        server = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(PORT)]
            + ["--no-access-log"],
            env=env,
            cwd=ROOT,
            stdout=log,
            stderr=log,
        )
        try:
            for _ in range(60):
                try:
                    urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health/live", timeout=2)
                    break
                except OSError:
                    time.sleep(1)
            else:
                raise SystemExit("The server didn't start:\n" + (folder / "server.log").read_text())
            subprocess.run(
                [sys.executable, "-m", "locust", "-f", str(ROOT / "perf" / "locustfile.py")]
                + ["--headless", "--only-summary", "-u", str(opt.users), "-r", str(opt.users)]
                + ["-t", f"{opt.seconds}s", "--host", f"http://127.0.0.1:{PORT}"]
                + ["--csv", str(folder / "out")],
                env=env,
                cwd=ROOT,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        finally:
            server.terminate()
            server.wait(20)
            log.close()
        print(f"{platform.platform()}, {os.cpu_count()} logical CPUs, Python", end=" ")
        print(f"{platform.python_version()}, SQLite, 1 server process")
        print(f"{opt.users} simultaneous visitors for {opt.seconds} seconds\n")
        print("| Request | Count | Per second | Average ms | P95 ms | P99 ms | Errors |")
        print("|---|---|---|---|---|---|---|")
        with open(folder / "out_stats.csv", newline="") as f:
            for r in csv.DictReader(f):
                n, bad = int(r["Request Count"]), int(r["Failure Count"])
                name = f"{r['Type']} {r['Name']}".strip()
                print(
                    f"| {name} | {n} | {float(r['Requests/s']):.1f} "
                    f"| {float(r['Average Response Time']):.0f} | {r['95%']} | {r['99%']} "
                    f"| {bad / n if n else 0:.2%} |"
                )
        subprocess.run([*me, "--check"], env=env, cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
