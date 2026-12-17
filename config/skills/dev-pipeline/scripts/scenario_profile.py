"""TypeSpec profile dispatch, using the existing approval and evidence protocols."""

import json
from contextlib import contextmanager
from pathlib import Path

from scenario_contract import (
    GENERATED,
    PENDING,
    PROFILE,
    check_artifact,
    locked_contract,
    materialize,
    prepare,
    secure_path,
)
from scenario_graph import impact, publish
from scenario_qa import approval, archive_retired, candidate, freeze
from scenario_runner import publish_run, run_case
from scenario_spec import (
    LOCK,
    OUT,
    compile_spec,
    digest,
    read_json,
    require,
    save,
    snapshot,
)

STATE = Path(".pi/pipeline-state.json")
LOCK_DIR = Path(str(STATE) + ".lock")
ACCEPTED = OUT / "contract-accepted.json"


def emit(data):
    print(json.dumps(data, ensure_ascii=False, indent=2))


def enabled():
    # Keep unprofiled applications on the original code path. Detect removal too.
    from scenario_spec import mapping

    config = Path("spec/scenarios.yaml")
    return (config.exists() and "contracts" in mapping(config)) or (
        LOCK.exists() and "api" in read_json(LOCK)
    )


@contextmanager
def project_lock(pi=False, held=None):
    if held:
        require(
            pi and not LOCK_DIR.is_symlink() and LOCK_DIR.is_dir(),
            "Нет блокировки контроллера Pi для профиля TypeSpec",
        )
        owner = LOCK_DIR / "owner"
        require(
            not owner.is_symlink()
            and owner.is_file()
            and owner.read_text().strip() == held,
            "Блокировка TypeSpec принадлежит другому запуску Pi",
        )
        yield
        return
    secure_path(LOCK_DIR)
    STATE.parent.mkdir(exist_ok=True)
    try:
        LOCK_DIR.mkdir()
    except FileExistsError as exc:
        raise ValueError(
            "Контроллер занят или осталась блокировка .pi/pipeline-state.json.lock; проверьте процессы"
        ) from exc
    try:
        yield
    finally:
        LOCK_DIR.rmdir()


def result_metadata(api, *, generated=None, errors=(), **extras):
    api = api or {}
    result = dict(
        profile=PROFILE,
        operations=api.get("operations", {}),
        compatibility=api.get("compatibility"),
        expected_files=len(api.get("expected", {})),
        errors=list(errors),
        **extras,
    )
    if generated is not None:
        result["generation"] = {
            "status": "failed" if generated else "passed",
            "drift": generated,
        }
    return result


def check_frozen(context, reviewed):
    approved = reviewed["api"]
    require(
        all(
            approved.get(key) == value
            for key, value in locked_contract(context).items()
        ),
        "Чистая пересборка больше не совпадает с одобренным контрактом TypeSpec; нужен новый freeze",
    )
    return approved


def execute(action, sid, change, existing, pi, implementation, config, cases):
    require(
        not secure_path(PENDING).exists(),
        "Есть незаконченная замена SDK; сначала проверьте журнал восстановления",
    )
    version, files = snapshot(config)
    state_before = STATE.read_bytes() if pi else None
    lock_before = LOCK.read_bytes() if LOCK.exists() else None
    lock = json.loads(lock_before) if lock_before is not None else {}
    opt_approval = approval(change, pi)

    def guard():
        current, _ = snapshot(compile_spec(change)[0])
        require(
            current == version
            and (LOCK.read_bytes() if LOCK.exists() else None) == lock_before,
            "Входные данные или lock изменились во время проверки TypeSpec; результат устарел",
        )
        require(
            approval(change, pi) == opt_approval
            and (not pi or STATE.read_bytes() == state_before),
            "Одобрение или поколение задачи изменилось во время проверки TypeSpec; результат устарел",
        )

    if action in ("validate", "get", "run"):
        with prepare(cases, version["api_inputs"], build=action == "validate") as ctx:
            if action == "validate":
                guard()
                emit(
                    result_metadata(
                        ctx,
                        scenarios=len(cases),
                        api_scenarios=len(ctx["cases"]),
                        preview=check_artifact(ctx["expected"]),
                        status="preview",
                    )
                )
                return 0
            if action == "get":
                row = dict(cases[sid])
                if "operation" in row:
                    row["api"] = ctx["operations"][row["operation"]]
                guard()
                emit(row)
                return 0
            run = run_case(config, cases[sid], version, http=ctx, persist=False)
            guard()
            publish_run(cases[sid], run)
            try:
                locked = opt_approval == candidate(cases, version, lock)["sha256"]
            except ValueError:
                locked = False
            publish(
                cases,
                version,
                files,
                locked,
                contracts=result_metadata(ctx, status="partial"),
            )
            print(sid, run["status"], *run["errors"], flush=True)
            return int(run["status"] != "passed")

    if action == "freeze":
        with prepare(cases, version["api_inputs"], build=True) as ctx:
            api = locked_contract(ctx)
            if (
                lock_before is not None
                and opt_approval == digest(lock_before)
                and lock.get("api", {}).get("expected")
            ):
                api["previous"] = lock["api"]["expected"]
            guard()
            freeze(cases, version, lock, existing, api=api)
            reviewed = candidate(cases, version, read_json(LOCK))
            emit(reviewed)
            return 0

    if action == "impact":
        emit(impact(cases, files))
        return 0

    if action == "review":
        reviewed = candidate(cases, version, lock)
        reviewed["preview"] = check_artifact(reviewed["api"]["expected"])
        guard()
        emit(reviewed)
        return 0

    approved = None
    if action in ("ready", "codegen", "codegen-check", "verify"):
        reviewed = candidate(cases, version, lock)
        require(
            opt_approval and opt_approval == reviewed["sha256"],
            "Нет независимого одобрения текущего lock. Сверьте SHA-256 через review.",
        )
        approved = reviewed["api"]
        if action == "codegen":
            if pi:
                require(
                    json.loads(state_before).get("stage") == "implementation",
                    "Генерация SDK разрешена только в implementation",
                )
            else:
                require(
                    implementation and not STATE.exists(),
                    "Используйте --implementation после утверждения или вызовите генерацию из Pi на стадии implementation",
                )
        if action == "ready" and pi:
            require(
                all(
                    item["code"] == version["code"]
                    for item in lock["evidence"].values()
                ),
                "Файлы изменены после freeze до implementation. Сверьте изменения с исходным прогоном QA.",
            )
        if action == "codegen" and not pi:
            # In a standalone run the explicit implementation request replaces
            # the controller stage, not approval of any preparatory source edits.
            require(
                all(
                    item["code"] == version["code"]
                    for item in lock["evidence"].values()
                )
                or not check_artifact(approved["expected"]),
                "Перед первой генерацией сохраните исходное дерево QA (или пройдите ready в Pi)",
            )
        with prepare(
            cases,
            version["api_inputs"],
            build=True,
            old_sdk=action in ("codegen", "verify"),
        ) as ctx:
            check_frozen(ctx, reviewed)
            guard()
            if action == "ready":
                print("QA: критерии одобрены (TypeSpec)", opt_approval)
                return 0
            if action == "codegen":
                status = materialize(ctx, approved, guard)
                emit(
                    result_metadata(
                        approved, generated=[], status=status, approval=opt_approval
                    )
                )
                return 0
            artifact_drift = check_artifact(approved["expected"])
            errors = [
                "SDK отличается от одобренной чистой сборки: "
                + item["kind"]
                + " "
                + item["path"]
                for item in artifact_drift
            ]
            summary = result_metadata(
                approved,
                generated=artifact_drift,
                errors=errors,
                approval=opt_approval,
                status="failed" if errors else "checked",
            )
            if action == "codegen-check":
                emit(summary)
                return int(bool(errors))
            if errors:
                data = publish(cases, version, files, True, contracts=summary)
                emit(
                    dict(
                        metrics=data["metrics"],
                        errors=data["errors"],
                        contracts=summary,
                    )
                )
                return 1

            runs = {
                sid: run_case(
                    config,
                    case,
                    version,
                    http=ctx,
                    client_root=GENERATED if case.get("operation") else None,
                    persist=False,
                )
                for sid, case in sorted(cases.items())
            }
            prior = {}
            for previous_sid in ctx["compatibility"].get("scenarios", []):
                run = run_case(
                    config,
                    cases[previous_sid],
                    version,
                    http=ctx,
                    client_root=ctx["old_sdk"],
                    persist=False,
                )
                prior[previous_sid] = dict(
                    status=run["status"],
                    run_id=run["run_id"],
                    http=run.get("http"),
                    errors=run["errors"],
                )
            guard()
            require(
                not check_artifact(approved["expected"]),
                "SDK изменился при выполнении verify; результат устарел",
            )
            for key, run in runs.items():
                publish_run(cases[key], run)
                print(key, run["status"], *run["errors"], flush=True)
            archive_retired(cases)
            summary.update(baseline_runs=prior, status="verified")
            for key, run in prior.items():
                if run["status"] != "passed":
                    summary["errors"].append(
                        f"{key}: прежний клиент не прошёл сценарий"
                    )
            if summary["errors"] or any(r["status"] != "passed" for r in runs.values()):
                summary["status"] = "failed"
            data = publish(cases, version, files, True, full=True, contracts=summary)
            if not data["errors"]:
                save(
                    ACCEPTED,
                    dict(
                        version=version,
                        contracts=summary,
                        runs={
                            key: dict(
                                run_id=r["run_id"],
                                status=r["status"],
                                behavior=r.get("behavior"),
                                http=r.get("http"),
                            )
                            for key, r in runs.items()
                        },
                    ),
                )
            emit(
                dict(metrics=data["metrics"], errors=data["errors"], contracts=summary)
            )
            return int(bool(data["errors"]))

    try:
        reviewed = candidate(cases, version, lock)
        locked = bool(opt_approval and opt_approval == reviewed["sha256"])
        api = reviewed["api"]
    except ValueError:
        locked, api = False, lock.get("api")
    current_proof = read_json(ACCEPTED, {})
    drift = check_artifact(api["expected"]) if api and "expected" in api else None
    errors = []
    if drift:
        errors.extend("SDK: " + item["kind"] + " " + item["path"] for item in drift)
    if (
        current_proof.get("version") != version
        or current_proof.get("contracts", {}).get("approval") != opt_approval
    ):
        errors.append("Для этих входов TypeSpec нет полного успешного verify")
    summary = result_metadata(
        api,
        generated=drift,
        errors=errors,
        status="failed" if errors or not locked else "verified",
    )
    guard()
    data = publish(cases, version, files, locked, contracts=summary)
    if action in ("trace", "code"):
        entry = data["scenarios"][sid]
        emit(
            dict(
                status=entry["status"],
                data=entry["run"].get("spans" if action == "trace" else "calls", []),
                http=entry["run"].get("http"),
            )
        )
        return int(entry["status"] in ("missing", "stale"))
    if action == "prepare-serve":
        return 0
    require(action == "drift", "Неизвестное действие TypeSpec")
    emit(dict(metrics=data["metrics"], errors=data["errors"], contracts=summary))
    return int(bool(data["errors"]))
