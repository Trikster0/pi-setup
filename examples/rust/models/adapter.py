"""Replay the current history through a binary that calls the real Rust crate."""

import json
import subprocess

_BINARY = None


def create():
    global _BINARY
    if _BINARY is None:
        built = subprocess.run(
            [
                "cargo",
                "build",
                "--quiet",
                "--locked",
                "--bin",
                "behavior_bridge",
                "--message-format=json",
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        executables = [
            item["executable"]
            for line in built.stdout.splitlines()
            if (item := json.loads(line)).get("executable")
            and item.get("target", {}).get("name") == "behavior_bridge"
        ]
        _BINARY = executables[-1]
    return []


def observe(history):
    # The binary exits after each history; no child process survives a replay.
    assert _BINARY is not None
    proc = subprocess.run(
        [_BINARY, *history], capture_output=True, text=True, check=True
    )
    return json.loads(proc.stdout)


def apply(app, action):
    app.append(action)
    return observe(app)["answer"]


def snapshot(app):
    return observe(app)["snapshot"]
