# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise optional WirePlumber service setup without modifying host services."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTLET = ROOT / "devario-core/wireplumber/wireplumber.install"
BASH = shutil.which("bash")
assert BASH is not None, "bash is required to exercise the scriptlets"
SYSTEMCTL = shutil.which("systemctl")
UNIT = "wireplumber.service"

requires_systemctl = pytest.mark.skipif(
    not SYSTEMCTL, reason="systemctl is needed for offline integration checks"
)


def run_action(action, root, prelude=""):
    assert BASH is not None
    env = dict(os.environ, PATH=str(root / "bin"), TEST_ROOT=str(root))
    result = subprocess.run(
        [
            BASH,
            "-e",
            "-c",
            prelude + '\nsource "$1"; '
            'if declare -F "$2" >/dev/null; then "$2" 0.5.18-2 0.5.18-1; fi',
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
    units = tmp_path / "usr/lib/systemd/user"
    units.mkdir(parents=True)
    (tmp_path / "etc/systemd/user").mkdir(parents=True)
    (units / UNIT).write_text(
        "[Service]\nType=simple\nExecStart=/usr/bin/true\n"
        "[Install]\nWantedBy=pipewire.service\n"
        "Alias=pipewire-session-manager.service\n"
    )
    return tmp_path


@pytest.mark.parametrize("action", ["post_install", "pre_remove"])
def test_missing_systemctl_does_not_abort_install_or_removal(root, action):
    result = run_action(action, root)
    assert "systemctl is unavailable" in result.stderr


@pytest.mark.parametrize(
    ("action", "operation"), [("post_install", "enable"), ("pre_remove", "disable")]
)
def test_systemctl_failure_is_reported_without_aborting(root, action, operation):
    assert BASH is not None
    tool = root / "bin/systemctl"
    tool.write_text("#!" + BASH + '\nprintf "fixture failure\\n" >&2\nexit 1\n')
    tool.chmod(0o755)
    result = run_action(action, root)
    assert "fixture failure" in result.stderr
    assert f"systemctl --global {operation} {UNIT}" in result.stderr


def test_upgrade_defines_no_action_so_service_state_is_preserved(root):
    assert BASH is not None
    result = run_action(
        "post_upgrade", root, "systemctl() { echo unexpected-systemctl >&2; return 1; }"
    )
    assert result.stderr == ""
    defined = subprocess.run(
        [BASH, "-c", 'source "$1"; declare -F post_upgrade', "fixture", str(SCRIPTLET)],
        capture_output=True,
        text=True,
    )
    assert defined.stdout.strip() == ""


@requires_systemctl
def test_real_systemctl_enables_and_removes_service_offline(root):
    assert SYSTEMCTL is not None
    prelude = 'systemctl() { "' + SYSTEMCTL + '" --root="$TEST_ROOT" "$@"; }'
    wants = root / "etc/systemd/user/pipewire.service.wants" / UNIT
    alias = root / "etc/systemd/user/pipewire-session-manager.service"
    run_action("post_install", root, prelude)
    assert wants.is_symlink()
    assert alias.readlink() == Path("/usr/lib/systemd/user") / UNIT
    run_action("pre_remove", root, prelude)
    assert not wants.is_symlink()
    assert not alias.is_symlink()


@requires_systemctl
def test_real_systemctl_preserves_administrator_mask(root):
    assert SYSTEMCTL is not None
    prelude = 'systemctl() { "' + SYSTEMCTL + '" --root="$TEST_ROOT" "$@"; }'
    config = root / "etc/systemd/user"
    mask = config / UNIT
    mask.symlink_to("/dev/null")
    result = run_action("post_install", root, prelude)
    assert mask.readlink() == Path("/dev/null")
    assert "could not enable" in result.stderr
    assert not (config / "pipewire.service.wants" / UNIT).is_symlink()
