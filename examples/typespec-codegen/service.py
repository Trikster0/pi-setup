"""Synthetic email receiver. Listen only on loopback; X-Tenant is a fixture, not authentication."""

import json
import sqlite3
import sys
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY NOT NULL,
    tenant TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS receipts (
    tenant TEXT NOT NULL,
    email_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    task_id TEXT NOT NULL REFERENCES tasks(id),
    PRIMARY KEY (tenant, email_id)
);
"""


def receive(db, tenant, email_id, subject):
    with closing(sqlite3.connect(db, timeout=5)) as connection, connection:
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("BEGIN IMMEDIATE")
        current = connection.execute(
            "SELECT subject, task_id FROM receipts WHERE tenant = ? AND email_id = ?",
            (tenant, email_id),
        ).fetchone()
        if current:
            if subject != current[0]:
                return 409, {"error": "email_conflict"}
            task_id = current[1]
        else:
            task_id = uuid4().hex
            connection.execute("INSERT INTO tasks VALUES (?, ?)", (task_id, tenant))
            connection.execute(
                "INSERT INTO receipts VALUES (?, ?, ?, ?)",
                (tenant, email_id, subject, task_id),
            )
        return 200, {"status": "processed", "taskId": task_id}


class Handler(BaseHTTPRequestHandler):
    db: Path

    def reply(self, status, data):
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/emails":
            return self.reply(404, {"error": "not_found"})
        try:
            length = int(self.headers.get("Content-Length", "0"))
            tenant = self.headers.get("X-Tenant")
            if not (
                tenant
                and 0 < length <= 8192
                and self.headers.get_content_type() == "application/json"
            ):
                raise ValueError("bad metadata")
            body = json.loads(self.rfile.read(length))
            if (
                not isinstance(body, dict)
                or not isinstance(body.get("id"), str)
                or not body["id"]
            ):
                raise ValueError("bad id")
            if not isinstance(body.get("subject"), str):
                raise TypeError("bad subject")
        except (TypeError, ValueError):
            return self.reply(400, {"error": "invalid_email"})
        return self.reply(*receive(self.db, tenant, body["id"], body["subject"]))

    def log_message(self, _format, *_args):
        pass


def main(db):
    with closing(sqlite3.connect(db)) as connection:
        connection.executescript(SCHEMA)

    Handler.db = db
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main(Path(sys.argv[1]))
