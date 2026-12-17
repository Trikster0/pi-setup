"""Scratch helpers for the synthetic fault fixtures, not a way to publish SDKs."""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
GENERATED = ROOT / "generated"
SCRIPTS = ROOT.parents[1] / "config/skills/dev-pipeline/scripts"
sys.path.insert(0, str(SCRIPTS))

from scenario_contract import (  # noqa: E402
    build_sdk,
    compile_schema,
    differences,
    manifest,
    source_files,
)


def build(output, *, source=None):
    if output.resolve().is_relative_to(ROOT):
        raise ValueError("Synthetic test outputs must be outside this example")
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        schema, _ = compile_schema(
            work / "project",
            source_files(),
            test_override=source.encode() if source is not None else None,
        )
        build_sdk(schema, output, "email_pilot_client", work)


def check(generated=GENERATED):
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp) / "first", Path(tmp) / "second"
        build(a)
        build(b)
        if diff := differences(manifest(a), manifest(b)):
            raise ValueError(
                "Builds not reproducible: " + ", ".join(item["path"] for item in diff)
            )
        if diff := differences(manifest(a), manifest(generated)):
            raise ValueError(
                "Generated artifact drift: " + ", ".join(item["path"] for item in diff)
            )
        print(
            f"CODEGEN PASS: two clean builds and example tree match ({len(manifest(a))} files)"
        )
