"""Independent oracles for the loopback HTTP and scratch SQLite pilot."""

import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx2
from codegen import GENERATED, ROOT, build, check, manifest
from email_pilot_client import Client
from email_pilot_client.api.default import receive_email
from email_pilot_client.models import Email, Receipt
from email_pilot_client.types import UNSET
from email_stand import assert_one, service, stored
from openapi_core import OpenAPI
from openapi_core.datatypes import RequestParameters
from openapi_core.exceptions import OpenAPIError
from scenario_http import WireError as ProfileError
from scenario_http import attach_sdk, validate_cases
from service import Handler
from werkzeug.datastructures import Headers

OPENAPI = GENERATED / "openapi.json"
EMAIL = Email(id="E-7", subject="Synthetic enquiry")


class WireError(ValueError):
    pass


def assert_wire(api, response):
    url = urlsplit(str(response.request.url))
    if (response.request.method, url.path) != ("POST", "/emails"):
        raise WireError("Wrong operation: expected receiveEmail POST /emails")
    request = SimpleNamespace(
        host_url=f"{url.scheme}://{url.netloc}",
        path=url.path,
        method=response.request.method.lower(),
        parameters=RequestParameters(header=Headers(dict(response.request.headers))),
        content_type=response.request.headers.get("content-type", "").lower(),
        body=response.request.content,
    )
    raw = SimpleNamespace(
        status_code=response.status_code,
        headers=Headers(dict(response.headers)),
        content_type=response.headers.get("content-type", "").lower(),
        data=response.read(),
    )
    try:
        api.validate_request(request)
        api.validate_response(request, raw)
    except OpenAPIError as exc:
        raise WireError(f"OpenAPI rejected the raw exchange: {exc}") from exc
    if raw.status_code == 200:
        data = response.json()
        if data["status"] == "pending" and "taskId" in data:
            raise WireError("taskId must be absent for pending")
        if data["status"] == "processed" and "taskId" not in data:
            raise WireError("taskId is required for processed")


def call(url, *, email=EMAIL, tenant="A", schema=OPENAPI):
    api = OpenAPI.from_file_path(schema)
    with httpx2.Client(
        base_url=url,
        trust_env=False,
        timeout=7,
        event_hooks={"response": [lambda response: assert_wire(api, response)]},
    ) as transport:
        client = Client(base_url=url, raise_on_unexpected_status=True).set_httpx_client(
            transport
        )
        return receive_email.sync_detailed(client=client, body=email, x_tenant=tenant)


@contextmanager
def reply(body):
    class Fixture(Handler):
        def do_POST(self):
            self.reply(200, body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        thread = threading.Thread(
            target=server.serve_forever, kwargs={"poll_interval": 0.02}
        )
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            thread.join(timeout=3)


def processed(result):
    if not (result.status_code == 200 and result.parsed.status.value == "processed"):
        raise AssertionError(
            f"Expected a processed receipt, got HTTP {result.status_code}"
        )
    return result.parsed.task_id


class WireTests(unittest.TestCase):
    def checked(self, body, expected_status):
        sid = "SC-999"
        operation = {"id": "receiveEmail", "method": "post", "path": "/emails"}
        document = json.loads(OPENAPI.read_bytes())
        case = validate_cases(
            document,
            {"receiveEmail": operation},
            {sid: {"operation": "receiveEmail"}},
            {
                sid: {
                    "exchanges": [
                        {
                            "request": {
                                "path": "/emails",
                                "headers": {"X-Tenant": "A"},
                                "body": {"id": "E-7", "subject": "Synthetic enquiry"},
                            },
                            "status": 200,
                            "equals": {"/status": expected_status},
                            "absent": ["/taskId"]
                            if expected_status == "pending"
                            else [],
                            "nonempty": ["/taskId"]
                            if expected_status == "processed"
                            else [],
                        }
                    ],
                },
            },
        )[sid]
        with tempfile.TemporaryDirectory() as tmp, reply(body) as url:
            context = Path(tmp) / "context.json"
            context.write_text(
                json.dumps(
                    {
                        "document": document,
                        "id": sid,
                        "operation": operation,
                        "case": case,
                        "evidence": str(Path(tmp) / "wire.json"),
                        "client_root": str(GENERATED),
                    }
                )
            )
            with (
                patch.dict(os.environ, {"SCENARIO_HTTP_CONTEXT": str(context)}),
                httpx2.Client(base_url=url, trust_env=False, timeout=7) as transport,
            ):
                client = attach_sdk(Client(base_url=url).set_httpx_client(transport))
                return receive_email.sync_detailed(
                    client=client, body=EMAIL, x_tenant="A"
                )

    def test_valid_pending_omits_id_in_sdk_roundtrip(self):
        result = self.checked({"status": "pending"}, "pending")
        self.assertIs(result.parsed.task_id, UNSET)
        self.assertEqual(result.parsed.to_dict(), {"status": "pending"})

    def test_valid_processed_preserves_id(self):
        result = self.checked({"status": "processed", "taskId": "T-9"}, "processed")
        self.assertEqual(processed(result), "T-9")

    def test_invalid_states_are_rejected_before_sdk_parsing(self):
        cases = (
            ({"status": "pending", "taskId": "T-9"}, "pending", "response_assertion"),
            ({"status": "pending", "taskId": None}, "pending", "response_schema"),
            ({"status": "pending", "taskId": ""}, "pending", "response_schema"),
            ({"status": "processed"}, "processed", "response_assertion"),
            ({"status": "processed", "taskId": None}, "processed", "response_schema"),
            ({"status": "processed", "taskId": ""}, "processed", "response_schema"),
        )
        for body, expected_status, error in cases:
            with (
                self.subTest(body=body),
                patch.object(
                    Receipt,
                    "from_dict",
                    side_effect=AssertionError("SDK parsed an invalid response"),
                ) as parser,
            ):
                with self.assertRaisesRegex(ProfileError, error):
                    self.checked(body, expected_status)
                parser.assert_not_called()


class PersistedTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(tmp) / "fixture.sqlite"

    def test_retry_after_process_restart(self):
        with service(self.db) as url:
            first = processed(call(url))
        assert_one(self.db, first)
        with service(self.db) as url:
            second = processed(call(url))
        self.assertEqual(second, first)
        assert_one(self.db, first)

    def test_concurrent_retries_on_a_new_key(self):
        barrier = threading.Barrier(8, timeout=10)

        def request(url):
            barrier.wait()
            return processed(call(url))

        with service(self.db) as url, ThreadPoolExecutor(max_workers=8) as pool:
            ids = list(pool.map(request, [url] * 8))
        self.assertEqual(len(set(ids)), 1)
        assert_one(self.db, ids[0])

    def test_content_conflict_and_other_tenant(self):
        with service(self.db) as url:
            first = processed(call(url))
            changed = call(url, email=Email(id="E-7", subject="Different content"))
            self.assertEqual(changed.status_code, 409)
            self.assertEqual(changed.parsed.error, "email_conflict")
            assert_one(self.db, first)
            other = processed(call(url, tenant="B"))
        self.assertNotEqual(first, other)
        self.assertEqual(set(stored(self.db)[0]), {(first, "A"), (other, "B")})
        self.assertEqual(
            stored(self.db)[1],
            [
                ("A", "E-7", "Synthetic enquiry", first),
                ("B", "E-7", "Synthetic enquiry", other),
            ],
        )

    def test_green_http_cannot_hide_a_duplicate_persisted_task(self):
        with service(self.db) as url:
            with closing(sqlite3.connect(self.db)) as connection, connection:
                connection.execute("""
                    CREATE TRIGGER fault_duplicate AFTER INSERT ON receipts BEGIN
                        INSERT INTO tasks VALUES ('duplicate-task', NEW.tenant);
                    END
                """)
            first = processed(call(url))
            self.assertEqual(processed(call(url)), first)
        with self.assertRaisesRegex(
            AssertionError, "Expected one persisted task, found 2"
        ):
            assert_one(self.db, first)


class BuildTests(unittest.TestCase):
    def test_reproducibility_and_artifact_drift(self):
        check()
        with tempfile.TemporaryDirectory() as tmp:
            dirty = Path(tmp) / "generated"
            shutil.copytree(
                GENERATED, dirty, ignore=shutil.ignore_patterns("__pycache__")
            )
            path = dirty / "email_pilot_client/models/receipt.py"
            path.write_bytes(path.read_bytes() + b"\n# synthetic stale SDK\n")
            before = manifest(dirty)
            with self.assertRaisesRegex(
                ValueError,
                "Generated artifact drift: email_pilot_client/models/receipt.py",
            ):
                check(dirty)
            self.assertEqual(manifest(dirty), before)

    def test_breaking_type_and_compatible_addition(self):
        version = subprocess.run(
            ["oasdiff", "--version"], capture_output=True, text=True, check=True
        )
        self.assertRegex(version.stdout + version.stderr, r"\b1\.45\.0\b")
        source = (ROOT / "spec/contracts/main.tsp").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            breaking, additive = Path(tmp) / "breaking", Path(tmp) / "additive"
            build(
                breaking,
                source=source.replace(
                    "@minLength(1) taskId?: string;", "taskId?: int32;"
                ),
            )
            build(
                additive,
                source=source.replace(
                    "model Email {", "model Email {\n  sourceLabel?: string;"
                ).replace("model Receipt {", "model Receipt {\n  traceLabel?: string;"),
            )

            def diff(candidate):
                return subprocess.run(
                    [
                        "oasdiff",
                        "breaking",
                        OPENAPI,
                        candidate / "openapi.json",
                        "--fail-on",
                        "WARN",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )

            rejected = diff(breaking)
            self.assertEqual(rejected.returncode, 1, rejected.stdout + rejected.stderr)
            self.assertIn("taskId", rejected.stdout)
            self.assertIn("type", rejected.stdout.lower())
            accepted = diff(additive)
            self.assertEqual(accepted.returncode, 0, accepted.stdout + accepted.stderr)
            with reply(
                {"status": "processed", "taskId": "T-9", "traceLabel": "synthetic"}
            ) as url:
                result = call(url, schema=additive / "openapi.json")
                self.assertEqual(processed(result), "T-9")
                self.assertEqual(result.parsed.to_dict()["traceLabel"], "synthetic")


if __name__ == "__main__":
    unittest.main()
