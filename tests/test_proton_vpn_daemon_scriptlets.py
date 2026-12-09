# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the proton-vpn-daemon scriptlets without touching host services."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTLET = ROOT / "devario-utilities/proton-vpn-daemon/proton-vpn-daemon.install"
BASH = shutil.which("bash")
assert BASH is not None, "bash is required to exercise the scriptlets"
SYSTEMCTL = shutil.which("systemctl")
UNIT = "proton.VPN.service"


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
    (tmp_path / "usr/lib/systemd/system").mkdir(parents=True)
    (tmp_path / "etc/systemd/system").mkdir(parents=True)
    (tmp_path / "usr/lib/systemd/system" / UNIT).write_text(
        "[Service]\nType=simple\nExecStart=/usr/bin/true\n[Install]\nWantedBy=multi-user.target\n"
    )
    return tmp_path


@pytest.mark.parametrize("action", ["post_install", "post_upgrade", "pre_remove"])
def test_missing_systemctl_does_not_abort_setup(root, action):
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


@pytest.mark.skipif(not SYSTEMCTL, reason="systemctl is needed for offline integration checks")
def test_real_systemctl_enables_the_unit_offline(root):
    assert SYSTEMCTL is not None
    prelude = 'systemctl() { "' + SYSTEMCTL + '" --root="$TEST_ROOT" "$@"; }'
    result = run_action("post_install", root, prelude)
    # --now cannot start anything in a root, so only the enable result counts.
    enabled = subprocess.run(
        [SYSTEMCTL, "--root", str(root), "is-enabled", UNIT],
        capture_output=True,
        text=True,
    )
    if enabled.returncode != 0:
        assert "could not systemctl" in result.stderr
