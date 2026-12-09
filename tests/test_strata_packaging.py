# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the setup helper without a GPU, network, model downloads or server."""

import json
import os
import subprocess
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
HELPER = ROOT / "devario-development/strata/setup-strata"

not_root = pytest.mark.skipif(os.geteuid() == 0, reason="helper intentionally refuses root")


@pytest.fixture
def stage(tmp_path):
    work = tmp_path
    log = work / "calls.jsonl"
    env = dict(
        os.environ,
        XDG_DATA_HOME=str(work / "data"),
        STRATA_BIN=str(work / "strata"),
        STRATA_TEST_LOG=str(log),
        PATH=f"{work}:{os.environ['PATH']}",
    )
    env.pop("STRATA_TEST_RESULT", None)
    env.pop("STRATA_TEST_EXIT", None)

    def executable(name, contents):
        path = work / name
        path.write_text(contents)
        path.chmod(0o755)

    executable(
        "strata",
        """#!/usr/bin/env python3
import json, os, sys
with open(os.environ['STRATA_TEST_LOG'], 'a') as f:
    entry = {'args': sys.argv[1:], 'control': os.getenv('STRATA_CONTROL_INSTALL')}
    f.write(json.dumps(entry) + '\\n')
if '--output' in sys.argv:
    print(os.getenv('STRATA_TEST_RESULT', '{"ok": true, "urls": {"api": "http://127.0.0.1:8080/v1"}}'))
    sys.exit(int(os.getenv('STRATA_TEST_EXIT', '0')))
""",
    )
    executable("nvidia-smi", "#!/bin/sh\nprintf 'RTX 5090, 32768, 30000, 580.1\\n'\n")
    executable(
        "curl",
        """#!/usr/bin/env python3
import json, os, sys
with open(os.environ['STRATA_TEST_LOG'], 'a') as f:
    f.write(json.dumps({'curl': sys.argv[1:]}) + '\\n')
print('{"status":"ok"}')
""",
    )

    def run_helper(*args, success=True):
        result = subprocess.run(
            ["bash", str(HELPER), *args], env=env, text=True, capture_output=True
        )
        if success:
            assert result.returncode == 0, result.stderr
        else:
            assert result.returncode != 0, result.stdout
        return result

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    return types.SimpleNamespace(work=work, env=env, run_helper=run_helper, calls=calls)


@pytest.mark.parametrize(
    "args",
    [("--dry-run",), ("--dry-run", "--stop"), ("--stop", "--dry-run")],
)
def test_dry_run_is_inert_even_with_stop_in_either_order(stage, args):
    stage.run_helper(*args)
    assert stage.calls() == []


def test_defaults_and_alternative_models(stage):
    plan = stage.run_helper("--dry-run").stdout
    for value in (
        "--family nvfp4",
        "--model NVFP4",
        "--context 64k",
        "vram-reserve-mib=2560",
        "--parallel 1",
        "--access local",
    ):
        assert value in plan
    for quant, family, model in (
        ("q5", "unsloth", "UD-Q5_K_XL"),
        ("q4", "unsloth", "UD-Q4_K_XL"),
        ("iq3", "qwen", "IQ3_S"),
    ):
        plan = stage.run_helper("--dry-run", "--quant", quant).stdout
        assert f"--family {family} --model {model}" in plan


@pytest.mark.parametrize(
    "args",
    [
        ("--context", "999999999k"),
        ("--context", "0"),
        ("--port", "65536"),
        ("--port", "0"),
        ("--gpu", "-1"),
        ("--vram-reserve-mib", "-1"),
        ("--quant", "bogus"),
        ("--vision", "bogus"),
        ("--context",),
        ("--setup-only", "--tune", "quick"),
        ("--setup-only", "--stop"),
        ("--status", "--stop"),
    ],
)
def test_rejects_invalid_values_and_conflicting_modes_before_execution(stage, args):
    stage.run_helper(*args, success=False)
    assert stage.calls() == []


@not_root
def test_setup_only_prepares_without_launching_and_preserves_path_arguments(stage):
    data = str(stage.work / "models with spaces")
    stage.run_helper(
        "--no-start",
        "--vision",
        "off",
        "--context",
        "128K",
        "--data-dir",
        data,
        "--vram-reserve-mib",
        "4096",
    )
    calls = stage.calls()
    assert len(calls) == 3
    assert calls[1]["args"] == ["update", "--backend", "cuda", "--no-control"]
    install = calls[2]
    assert install["control"] == "1"
    assert install["args"][:2] == ["install", "--"]
    assert "--no-start" in install["args"]
    for option, value in (
        ("--vision", "no"),
        ("--context", "131072"),
        ("--data-dir", data),
        ("--vram-reserve-mib", "4096"),
        ("--host", "127.0.0.1"),
    ):
        assert install["args"][install["args"].index(option) + 1] == value


@not_root
def test_status_and_stop_do_not_prepare_or_download(stage):
    for action in ("status", "stop"):
        stage.run_helper(f"--{action}")
    assert [call["args"] for call in stage.calls()] == [
        ["launch", "--status"],
        ["launch", "--stop"],
    ]


@not_root
def test_launch_checks_health_before_reporting_ready(stage):
    result = stage.run_helper("--port", "08081")
    calls = stage.calls()
    assert "--plan" in calls[1]["args"]
    assert calls[2]["args"][-2:] == ["--output", "json"]
    assert calls[3]["curl"][-1] == "http://127.0.0.1:8081/health"
    assert "Strata is ready" in result.stdout


@not_root
def test_download_only_result_is_not_reported_as_serving(stage):
    stage.env["STRATA_TEST_RESULT"] = (
        '{"ok": true, "serving": false, "engine_problem": "no engine"}'
    )
    result = stage.run_helper(success=False)
    assert "Strata is not serving" in result.stderr
    assert not any("curl" in call for call in stage.calls())


@not_root
def test_launch_failure_is_not_hidden_by_tee(stage):
    stage.env["STRATA_TEST_EXIT"] = "5"
    stage.run_helper(success=False)
    assert not any("curl" in call for call in stage.calls())
