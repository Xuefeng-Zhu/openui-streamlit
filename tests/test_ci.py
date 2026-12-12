"""Exercise the push and pull request test command with a disposable Python stub."""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("probe", "expected"),
    [
        ("echo 'SCRIPT ERROR: probe' >&2", 1),
        ("echo 'ERROR: probe'", 1),
        ("exit 7", 7),
        ("echo 'WARNING: probe'", 0),
        (r"printf '\033[31mERROR:\033[0m probe\n'", 1),
        (r"printf 'working\rSCRIPT ERROR: probe\n' >&2", 1),
        ("echo 'ERROR: probe' >&2; exit 7", 7),
    ],
)
def test_ci_test_step(tmp_path, probe, expected):
    workflow = (ROOT / ".github/workflows/ci.yml").read_text()
    step = workflow.split("- name: Test\n", 1)[1].splitlines()[0].strip()
    assert step.startswith("run: ") and step.endswith("python -m pytest")
    stub = tmp_path / "python"
    stub.write_text(f"#!/bin/sh\n{probe}\n")
    stub.chmod(0o755)
    result = subprocess.run(
        ["bash", "-ec", step.removeprefix("run: ")],
        cwd=ROOT,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"},
        capture_output=True,
        text=True,
    )
    assert result.returncode == expected
    if "echo" in probe:
        assert probe.split("'")[1] in result.stdout + result.stderr
