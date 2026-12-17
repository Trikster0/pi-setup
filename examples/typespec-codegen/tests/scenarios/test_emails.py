import os

import httpx2
import pytest
from email_stand import assert_one, service, stored
from pytest_bdd import given, scenarios, then, when
from scenario_http import attach_raw, attach_sdk

scenarios("../../spec/features/api/email.feature")
SUBJECT = "Synthetic enquiry"


@given("подготовлено пустое тестовое хранилище", target_fixture="db")
def empty_store(tmp_path):
    return tmp_path / "scenario.sqlite"


@pytest.fixture
def results():
    return []


def post(url, email_id):
    body = {"id": email_id, "subject": SUBJECT}
    with httpx2.Client(base_url=url, trust_env=False, timeout=7) as transport:
        if email_id and os.environ.get("SCENARIO_HTTP_CLIENT") == "sdk":
            from email_pilot_client import Client
            from email_pilot_client.api.default import receive_email
            from email_pilot_client.models import Email

            client = attach_sdk(Client(base_url=url).set_httpx_client(transport))
            result = receive_email.sync_detailed(
                client=client, body=Email.from_dict(body), x_tenant="A"
            )
            return result.status_code, result.parsed.to_dict()
        attach_raw(transport)
        result = transport.post("/emails", json=body, headers={"X-Tenant": "A"})
        return result.status_code, result.json()


@when("клиент А отправляет письмо E-7")
@when("клиент А повторяет запрос после перезапуска сервиса")
def send(db, results):
    with service(db) as url:
        results.append(post(url, "E-7"))


@when("клиент А отправляет письмо с пустым идентификатором")
def send_invalid(db, results):
    with service(db) as url:
        results.append(post(url, ""))


@then("ответы содержат одинаковый идентификатор задачи")
def same_task(results):
    assert len(results) == 2 and results[0][1]["taskId"] == results[1][1]["taskId"]


@then("открытое заново хранилище содержит одну задачу с идентификатором из ответа")
def stored_task(db, results):
    assert results[0][0] == 200 and results[0][1]["status"] == "processed"
    assert_one(db, results[0][1]["taskId"])


@then("сервис отвергает письмо и открытое заново хранилище пусто")
def rejected(db, results):
    assert results == [(400, {"error": "invalid_email"})]
    assert stored(db) == ([], [])
