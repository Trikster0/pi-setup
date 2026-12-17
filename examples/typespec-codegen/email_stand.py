"""Independent loopback server and persisted-data oracles for the example."""

import sqlite3
import subprocess
import sys
from contextlib import closing, contextmanager
from pathlib import Path
from selectors import EVENT_READ, DefaultSelector

ROOT = Path(__file__).resolve().parent


@contextmanager
def service(db):
    with subprocess.Popen(
        [sys.executable, ROOT / "service.py", db],
        stdout=subprocess.PIPE,
        text=True,
    ) as process:
        try:
            with DefaultSelector() as selector:
                selector.register(process.stdout, EVENT_READ)
                if not selector.select(timeout=10):
                    raise RuntimeError("Pilot service did not start")
            url = process.stdout.readline().strip()
            if not url.startswith("http://127.0.0.1:"):
                raise RuntimeError("Pilot service did not advertise a loopback URL")
            yield url
        finally:
            process.terminate()
            process.wait(timeout=10)


def stored(db):
    with closing(sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)) as connection:
        return (
            connection.execute("SELECT id, tenant FROM tasks ORDER BY id").fetchall(),
            connection.execute(
                "SELECT tenant, email_id, subject, task_id FROM receipts ORDER BY tenant"
            ).fetchall(),
        )


def assert_one(db, task_id):
    tasks, receipts = stored(db)
    if len(tasks) != 1:
        raise AssertionError(f"Expected one persisted task, found {len(tasks)}")
    if (tasks, receipts) != (
        [(task_id, "A")],
        [("A", "E-7", "Synthetic enquiry", task_id)],
    ):
        raise AssertionError(
            "Persisted task, receipt or email content diverges from the business oracle"
        )
