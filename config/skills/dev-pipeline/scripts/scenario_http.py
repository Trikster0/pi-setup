"""QA fixture and raw HTTP validation for the opt-in Python API profile.

Install observe as an httpx2 response event hook for raw calls, or attach_sdk
before invoking a generated operation. Only validator verdicts leave memory.
"""

import json
import os
import re
from collections import Counter
from http.cookies import SimpleCookie
from inspect import getfile
from pathlib import Path
from threading import Lock
from types import SimpleNamespace
from urllib.parse import parse_qsl, urlsplit

from openapi_core import OpenAPI
from openapi_core.datatypes import RequestParameters
from openapi_core.exceptions import OpenAPIError
from openapi_core.templating.paths.finders import APICallPathFinder
from werkzeug.datastructures import Headers, ImmutableMultiDict

LOCK = Lock()
MISSING = object()
ISSUES = frozenset(
    {
        "extra_exchange",
        "wrong_operation",
        "request_fixture",
        "request_schema",
        "response_status",
        "response_schema",
        "response_assertion",
        "invalid_wire",
    }
)


class WireError(ValueError):
    """Sanitized failure; do not chain a payload-bearing validator exception."""


def fail_if(condition, message):
    if condition:
        raise WireError(message)


def shape(value, required, optional=()):
    return isinstance(value, dict) and set(required) <= value.keys() <= set(
        required
    ) | set(optional)


def pointer_ok(pointer):
    return isinstance(pointer, str) and (
        pointer == ""
        or pointer.startswith("/")
        and not re.search(r"~(?![01])", pointer)
    )


def pointer_for(parts):
    return "".join(
        "/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts
    )


def at_pointer(data, pointer):
    for token in pointer[1:].split("/") if pointer else ():
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(data, dict) and token in data:
            data = data[token]
        elif (
            isinstance(data, list)
            and re.fullmatch(r"0|[1-9][0-9]*", token)
            and len(token) < 12
        ):
            index = int(token)
            if index >= len(data):
                return MISSING
            data = data[index]
        else:
            return MISSING
    return data


def json_bytes(value):
    return json.dumps(
        value, sort_keys=True, allow_nan=False, separators=(",", ":")
    ).encode()


def unique_object(pairs):
    value = dict(pairs)
    if len(value) != len(pairs):
        raise WireError("duplicate JSON member")
    return value


def json_body(data):
    parsed = json.loads(data, object_pairs_hook=unique_object) if data else MISSING
    if parsed is not MISSING:
        json_bytes(parsed)  # Reject non-JSON values such as NaN.
    return parsed


def make_request(host, path, method, headers, query, body):
    cookie = SimpleCookie()
    cookie.load(headers.get("cookie", ""))
    return SimpleNamespace(
        host_url=host,
        path=path,
        method=method.lower(),
        content_type=headers.get("content-type", "").lower(),
        body=body,
        parameters=RequestParameters(
            header=headers,
            query=ImmutableMultiDict(query),
            cookie=ImmutableMultiDict(
                (key, value.value) for key, value in cookie.items()
            ),
        ),
    )


def query_pairs(query):
    return [
        (key, value)
        for key, group in query.items()
        for value in (group if isinstance(group, list) else [group])
    ]


def op_match(api, request, op_id):
    return (
        APICallPathFinder(api.spec)
        .find(request.method, request.host_url + request.path)
        .operation["operationId"]
        == op_id
    )


def request_errors(api, request):
    result = []
    for outer in api.request_validator.iter_errors(request):
        error = outer
        found = False
        while error is not None:
            for schema_error in getattr(error, "schema_errors", ()):
                where = list(schema_error.absolute_path)
                location, name = (
                    getattr(outer, "location", None),
                    getattr(outer, "name", None),
                )
                if location and name:
                    where = [location, name, *where]
                result.append(
                    {"code": str(schema_error.validator), "path": pointer_for(where)}
                )
                found = True
            error = error.__cause__
        if not found:
            location, name = (
                getattr(outer, "location", None),
                getattr(outer, "name", None),
            )
            result.append(
                {
                    "code": type(outer).__name__,
                    "path": pointer_for([location, name]) if location and name else "",
                }
            )
    return result


def scalar(value):
    return value is None or type(value) in (str, bool, int, float)


def normalize_exchange(exchange, api, document, operation, label):
    fail_if(
        not shape(
            exchange,
            ("request", "status"),
            ("equals", "absent", "nonempty", "request_error"),
        ),
        f"{label}: неверная форма обмена",
    )
    request = exchange["request"]
    fail_if(
        not shape(request, ("path",), ("headers", "query", "body")),
        f"{label}: неверная форма request",
    )
    path = request["path"]
    fail_if(
        not isinstance(path, str)
        or not path.startswith("/")
        or path.startswith("//")
        or re.search(r"[\x00-\x20\x7f?#\\]", path),
        f"{label}: нужен относительный HTTP path без query",
    )
    headers = request.get("headers", {})
    fail_if(
        not isinstance(headers, dict)
        or not all(
            isinstance(k, str)
            and re.fullmatch(r"[A-Za-z0-9!#$%&'*+.^_\x60|~-]+", k)
            and isinstance(v, str)
            and not re.search(r"[\x00-\x1f\x7f]", v)
            for k, v in headers.items()
        ),
        f"{label}: неверные headers",
    )
    fail_if(
        len({k.lower() for k in headers}) != len(headers), f"{label}: повтор header"
    )
    headers = {k.lower(): v for k, v in headers.items()}
    query = request.get("query", {})
    fail_if(
        not isinstance(query, dict)
        or not all(
            isinstance(k, str)
            and (
                isinstance(v, str)
                or isinstance(v, list)
                and bool(v)
                and all(isinstance(item, str) for item in v)
            )
            for k, v in query.items()
        ),
        f"{label}: query должен содержать строки или списки строк",
    )
    status = exchange["status"]
    fail_if(
        type(status) is not int or not 100 <= status <= 599, f"{label}: неверный status"
    )
    responses = document["paths"][operation["path"]][operation["method"]]["responses"]
    fail_if(
        not {str(status), f"{status // 100}XX", "default"}.intersection(responses),
        f"{label}: HTTP {status} отсутствует в OpenAPI",
    )
    equals, absent, nonempty = (
        exchange.get(field, default)
        for field, default in (("equals", {}), ("absent", []), ("nonempty", []))
    )
    fail_if(
        not isinstance(equals, dict)
        or not all(pointer_ok(k) and scalar(v) for k, v in equals.items())
        or not all(
            isinstance(group, list) and all(pointer_ok(p) for p in group)
            for group in (absent, nonempty)
        )
        or set(absent).intersection(equals, nonempty)
        or set(absent).intersection(set(equals) | set(nonempty)),
        f"{label}: нужны JSON Pointer и скалярные ожидаемые значения",
    )
    negative = exchange.get("request_error")
    if "request_error" in exchange:
        fail_if(
            not (
                400 <= status < 500
                and shape(negative, ("code", "path"))
                and isinstance(negative["code"], str)
                and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", negative["code"])
                and pointer_ok(negative["path"])
            ),
            f"{label}: отрицательный обмен требует request_error (code, path) и 4xx",
        )
    try:
        json_bytes(equals)
        body = json_bytes(request["body"]) if "body" in request else None
    except (ValueError, TypeError):
        raise WireError(f"{label}: пример содержит значение вне JSON") from None
    validation_headers = Headers(headers)
    if body is not None and "content-type" not in headers:
        validation_headers["Content-Type"] = "application/json"
    sample = make_request(
        "http://127.0.0.1",
        path,
        operation["method"],
        validation_headers,
        query_pairs(query),
        body,
    )
    try:
        matches = op_match(api, sample, operation["id"])
        errors = request_errors(api, sample) if matches else []
    except OpenAPIError:
        raise WireError(f"{label}: маршрут не сопоставлен с OpenAPI") from None
    fail_if(not matches, f"{label}: пример относится к другой операции")
    fail_if(
        errors != ([negative] if negative is not None else []),
        f"{label}: запрос не соответствует OpenAPI или заявленной ошибке",
    )
    normalized = {
        "request": {"path": path, "headers": headers, "query": query},
        "status": status,
        "equals": equals,
        "absent": absent,
        "nonempty": nonempty,
    }
    if "body" in request:
        normalized["request"]["body"] = request["body"]
    if negative is not None:
        normalized["request_error"] = negative
    return normalized


def validate_cases(document, operations, scenarios, raw_cases):
    expected = {
        key: scenario["operation"]
        for key, scenario in scenarios.items()
        if "operation" in scenario
    }
    fail_if(
        not isinstance(raw_cases, dict) or raw_cases.keys() != expected.keys(),
        "http-cases.yaml: нужны ровно записи по всем API-сценариям",
    )
    api = OpenAPI.from_dict(document)
    normalized = {}
    covered = set()
    for sid, op_id in expected.items():
        spec = raw_cases[sid]
        fail_if(
            not shape(spec, ("exchanges",), ("baseline",))
            or not isinstance(spec["exchanges"], list)
            or not spec["exchanges"]
            or type(spec.get("baseline", False)) is not bool,
            f"{sid}: нужны непустые exchanges и необязательный baseline (bool)",
        )
        fail_if(op_id not in operations, f"{sid}: неизвестная операция {op_id}")
        operation = {**operations[op_id], "id": op_id}
        exchanges = [
            normalize_exchange(item, api, document, operation, f"{sid}, обмен {i}")
            for i, item in enumerate(spec["exchanges"], 1)
        ]
        if any(
            200 <= item["status"] < 300 and "request_error" not in item
            for item in exchanges
        ):
            covered.add(op_id)
        normalized[sid] = {
            "exchanges": exchanges,
            "baseline": spec.get("baseline", False),
        }
    fail_if(
        set(operations) != covered,
        f"Нет положительных HTTP-примеров: {', '.join(sorted(set(operations) - covered))}",
    )
    return normalized


def response_issues(context, expected, response):
    api = OpenAPI.from_dict(context["document"])
    request = response.request
    url = urlsplit(str(request.url))
    headers = Headers(request.headers.multi_items())
    query = parse_qsl(url.query, keep_blank_values=True, errors="strict")
    raw_request = make_request(
        f"{url.scheme}://{url.netloc}",
        url.path,
        request.method,
        headers,
        query,
        request.content,
    )
    try:
        if not op_match(api, raw_request, context["operation"]["id"]):
            return ["wrong_operation"]
    except OpenAPIError:
        return ["wrong_operation"]

    fixture = expected["request"]
    if (
        url.path != fixture["path"]
        or Counter(query) != Counter(query_pairs(fixture["query"]))
        or any(
            headers.getlist(key) != [value] for key, value in fixture["headers"].items()
        )
        or (bool(request.content) != ("body" in fixture))
        or (
            "body" in fixture
            and json_bytes(json_body(request.content)) != json_bytes(fixture["body"])
        )
    ):
        return ["request_fixture"]
    issues = []
    negative = expected.get("request_error")
    if request_errors(api, raw_request) != ([negative] if negative is not None else []):
        issues.append("request_schema")
    if response.status_code != expected["status"]:
        issues.append("response_status")
    response_headers = Headers(response.headers.multi_items())
    raw = SimpleNamespace(
        status_code=response.status_code,
        headers=response_headers,
        content_type=response_headers.get("content-type", "").lower(),
        data=response.read(),
    )
    try:
        api.validate_response(raw_request, raw)
    except OpenAPIError:
        return [*issues, "response_schema"]
    if expected["equals"] or expected["absent"] or expected["nonempty"]:
        data = json_body(raw.data)
        for pointer, value in expected["equals"].items():
            actual = at_pointer(data, pointer)
            if actual is MISSING or json_bytes(actual) != json_bytes(value):
                issues.append("response_assertion")
                break
        if any(
            at_pointer(data, pointer) is not MISSING for pointer in expected["absent"]
        ):
            issues.append("response_assertion")
        for pointer in expected["nonempty"]:
            actual = at_pointer(data, pointer)
            if not isinstance(actual, str) or not actual:
                issues.append("response_assertion")
                break
    return list(dict.fromkeys(issues))


def read_context():
    path = os.environ.get("SCENARIO_HTTP_CONTEXT")
    fail_if(not path, "Нет активного API-сценария")
    return json.loads(Path(path).read_bytes())


def record(response, *, sdk):
    context = read_context()
    evidence = Path(context["evidence"])
    with LOCK:
        rows = json.loads(evidence.read_bytes()) if evidence.exists() else []
        index = len(rows)
        expected = context["case"]["exchanges"]
        status = response.status_code if type(response.status_code) is int else None
        try:
            issues = (
                response_issues(context, expected[index], response)
                if index < len(expected)
                else ["extra_exchange"]
            )
        except (OpenAPIError, ValueError, TypeError, KeyError, AttributeError, OSError):
            issues = ["invalid_wire"]
        operation = context["operation"]
        rows.append(
            {
                "id": context["id"],
                "operation": operation["id"],
                "method": operation["method"],
                "path": operation["path"],
                "index": index + 1,
                "status": status,
                "sdk": sdk,
                "issues": issues,
            }
        )
        temporary = evidence.with_suffix(".tmp")
        temporary.write_bytes(json_bytes(rows))
        temporary.replace(evidence)
    fail_if(bool(issues), f"{context['id']}, HTTP {index + 1}: {', '.join(issues)}")


def guard_request(request):
    url = urlsplit(str(request.url))
    fail_if(
        url.scheme not in ("http", "https") or url.hostname not in ("127.0.0.1", "::1"),
        "API-профиль использует только отдельный loopback-стенд",
    )


def observe(response):
    guard_request(response.request)
    record(response, sdk=False)


def attach_raw(transport):
    """Use the same loopback guard and observation for pre-freeze and negative QA."""
    return attach_hooks(transport, observe)


def attach_hooks(transport, response_hook):
    import httpx2

    fail_if(
        not isinstance(transport, httpx2.Client), "Нужен синхронный транспорт httpx2"
    )
    old = transport.event_hooks
    transport.event_hooks = {
        **old,
        "request": [
            guard_request,
            *(h for h in old["request"] if h is not guard_request),
        ],
        "response": [
            response_hook,
            *(h for h in old["response"] if h is not response_hook),
        ],
    }
    return transport


def sdk_hook(response):
    guard_request(response.request)
    record(response, sdk=True)


def attach_sdk(client):
    """Attach validation ahead of the generated SDK parser; return the client."""
    root = read_context().get("client_root")
    fail_if(not root, "SDK недоступен на этапе исходной проверки")
    try:
        origin = Path(getfile(type(client))).resolve()
    except (TypeError, OSError):
        raise WireError("Не удалось определить происхождение SDK") from None
    fail_if(
        not Path(root).is_dir() or not origin.is_relative_to(Path(root).resolve()),
        "SDK загружен не из проверенного каталога",
    )
    attach_hooks(client.get_httpx_client(), sdk_hook)
    return client


def assess(context, evidence, require_sdk=False):
    """Fail closed on missing, mismatched, extra or non-SDK exchanges."""
    sid = context["id"]
    expected = context["case"]["exchanges"]
    operation = context["operation"]
    if not isinstance(evidence, list):
        return [f"{sid}: нет достоверных HTTP-свидетельств"]
    errors = []
    if len(evidence) != len(expected):
        errors.append(
            f"{sid}: требовалось {len(expected)} HTTP-обменов, получено {len(evidence)}"
        )
    for index, (row, fixture) in enumerate(zip(evidence, expected), 1):
        label = f"{sid}, HTTP {index}"
        if (
            not shape(
                row,
                (
                    "id",
                    "operation",
                    "method",
                    "path",
                    "index",
                    "status",
                    "sdk",
                    "issues",
                ),
            )
            or (row["id"], row["operation"], row["method"], row["path"], row["index"])
            != (sid, operation["id"], operation["method"], operation["path"], index)
            or type(row["index"]) is not int
            or type(row["sdk"]) is not bool
            or not isinstance(row["issues"], list)
            or not all(
                isinstance(code, str) and code in ISSUES for code in row["issues"]
            )
        ):
            errors.append(f"{label}: некорректное HTTP-свидетельство")
            continue
        if row["issues"]:
            errors.append(f"{label}: {', '.join(row['issues'])}")
        if type(row["status"]) is not int or row["status"] != fixture["status"]:
            errors.append(f"{label}: неожиданная категория HTTP-ответа")
        if require_sdk and 200 <= fixture["status"] < 300 and not row["sdk"]:
            errors.append(f"{label}: нет вызова проверенного SDK")
    return errors
