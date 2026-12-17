# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the tuxedo-control-center scriptlets without touching host services."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTLET = ROOT / "devario-utilities/tuxedo-control-center/tuxedo-control-center.install"
BASH = shutil.which("bash")
assert BASH is not None, "bash is required to exercise the scriptlets"
SYSTEMCTL = shutil.which("systemctl")
PPD = "power-profiles-daemon.service"


def run_action(action, root, prelude=""):
    assert BASH is not None
    env = dict(os.environ, PATH=str(root / "bin"), TEST_ROOT=str(root))
    result = subprocess.run(
        [
            BASH,
            "-e",
            "-c",
            prelude + '\nsource "$1"; if declare -F "$2" >/dev/null; then "$2"; fi',
            "fixture",
            str(SCRIPTLET),
            action,
        ],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result


@pytest.fixture
def root(tmp_path):
    (tmp_path / "bin").mkdir()
    return tmp_path


@pytest.fixture
def recorder(root):
    """A systemctl stub that records each invocation, one per line, in order."""
    assert BASH is not None
    tool = root / "bin/systemctl"
    tool.write_text("#!" + BASH + '\nprintf "%s\\n" "$*" >> "$TEST_ROOT/calls"\n')
    tool.chmod(0o755)
    return root


def recorded_calls(root):
    path = root / "calls"
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


@pytest.mark.parametrize("action", ["post_install", "post_upgrade", "pre_remove"])
def test_missing_systemctl_does_not_abort(root, action):
    result = run_action(action, root)
    assert "systemctl is unavailable" in result.stderr


@pytest.mark.parametrize("action", ["post_install", "post_upgrade", "pre_remove"])
def test_systemctl_failure_is_reported_without_aborting(root, action):
    assert BASH is not None
    tool = root / "bin/systemctl"
    tool.write_text("#!" + BASH + '\nprintf "fixture failure\\n" >&2\nexit 1\n')
    tool.chmod(0o755)
    result = run_action(action, root)
    assert "fixture failure" in result.stderr
    assert "could not systemctl" in result.stderr


def test_post_install_enables_tccd_then_masks_ppd(recorder):
    run_action("post_install", recorder)
    seen = recorded_calls(recorder)
    assert "daemon-reload" in seen
    assert "enable --now tccd" in seen
    assert "enable tccd-sleep" in seen
    assert f"mask --now {PPD}" in seen
    # PPD may only go down after the daemon that replaces it is enabled.
    assert seen.index(f"mask --now {PPD}") > seen.index("enable --now tccd")


def test_post_upgrade_remasks_ppd(recorder):
    run_action("post_upgrade", recorder)
    seen = recorded_calls(recorder)
    assert "try-restart tccd" in seen
    assert f"mask --now {PPD}" in seen


def test_pre_remove_stops_tccd_then_unmasks_ppd(recorder):
    run_action("pre_remove", recorder)
    assert recorded_calls(recorder) == [
        "disable --now tccd-sleep",
        "disable --now tccd",
        f"unmask {PPD}",
    ]


@pytest.mark.skipif(
    not SYSTEMCTL,
    reason="systemctl is needed for offline integration checks",
)
def test_real_systemctl_masks_and_unmasks_ppd_offline(root):
    assert SYSTEMCTL is not None
    prelude = 'systemctl() { "' + SYSTEMCTL + '" --root="$TEST_ROOT" "$@"; }'
    run_action("post_install", root, prelude)
    masked = root / "etc/systemd/system" / PPD
    assert masked.is_symlink()
    assert masked.readlink() == Path("/dev/null")

    run_action("pre_remove", root, prelude)
    assert not masked.exists()
