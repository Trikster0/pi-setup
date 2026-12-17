"""A real SQLite statement failure and a real lost HTTP response in scratch."""

import socket
import sqlite3
import tempfile
import threading
import unittest
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path

import httpx2
from email_stand import assert_one, service, stored
from service import Handler, receive

EMAIL = {"id": "E-7", "subject": "Synthetic enquiry"}


def send(client, url):
    return client.post(f"{url}/emails", json=EMAIL, headers={"X-Tenant": "A"})


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.db = (
            Path(self.enterContext(tempfile.TemporaryDirectory())) / "failure.sqlite"
        )
        self.client = self.enterContext(httpx2.Client(trust_env=False, timeout=7))
        with service(self.db):
            assert stored(self.db) == ([], [])

    def test_second_write_fails_and_does_not_leave_first_write(self):
        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.executescript("""
                CREATE TRIGGER fault_second_write BEFORE INSERT ON receipts
                WHEN EXISTS (SELECT 1 FROM tasks WHERE id = NEW.task_id)
                BEGIN
                    SELECT RAISE(ABORT, 'fixture: second write blocked');
                END;
            """)
        with self.assertRaisesRegex(sqlite3.IntegrityError, "second write blocked"):
            receive(self.db, "A", EMAIL["id"], EMAIL["subject"])
        self.assertEqual(stored(self.db), ([], []))

        with closing(sqlite3.connect(self.db)) as connection, connection:
            connection.execute("DROP TRIGGER fault_second_write")
        with service(self.db) as url:
            retry = send(self.client, url)
        self.assertEqual(retry.status_code, 200)
        assert_one(self.db, retry.json()["taskId"])

    def test_committed_response_lost_and_replayed_after_restart(self):
        class LostReply(Handler):
            def reply(self, _status, _data):
                # The application has returned from its SQL transaction; give
                # the caller EOF before writing any status line or headers.
                self.connection.shutdown(socket.SHUT_RDWR)

        LostReply.db = self.db
        with ThreadingHTTPServer(("127.0.0.1", 0), LostReply) as server:
            thread = threading.Thread(target=server.serve_forever)
            thread.start()
            try:
                url = f"http://127.0.0.1:{server.server_port}"
                with self.assertRaises(httpx2.RemoteProtocolError):
                    send(self.client, url)
            finally:
                server.shutdown()
                thread.join(timeout=3)
                assert not thread.is_alive()

        tasks, _ = stored(self.db)
        self.assertEqual(len(tasks), 1)
        committed_id = tasks[0][0]
        assert_one(self.db, committed_id)
        with service(self.db) as restarted:
            retry = send(self.client, restarted)
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["taskId"], committed_id)
        assert_one(self.db, committed_id)


if __name__ == "__main__":
    unittest.main()
