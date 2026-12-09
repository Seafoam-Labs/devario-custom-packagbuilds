# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise optional PipeWire socket setup without modifying host services."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "devario-core/pipewire"
BASH = shutil.which("bash")
assert BASH is not None, "bash is required to exercise the scriptlets"
SYSTEMCTL = shutil.which("systemctl")

requires_systemctl = pytest.mark.skipif(
    not SYSTEMCTL, reason="systemctl is needed for offline integration checks"
)


def run_action(package, action, root, prelude=""):
    assert BASH is not None
    env = dict(os.environ, PATH=str(root / "bin"), TEST_ROOT=str(root))
    result = subprocess.run(
        [
            BASH,
            "-e",
            "-c",
            prelude + '\nsource "$1"; '
            'if declare -F "$2" >/dev/null; then "$2" 1:1.6.9-2 1:1.6.9-1; fi',
            "fixture",
            str(RECIPE / (package + ".install")),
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


@pytest.mark.parametrize("package", ["pipewire", "pipewire-pulse"])
@pytest.mark.parametrize("action", ["post_install", "pre_remove"])
def test_missing_systemctl_does_not_abort_install_or_removal(root, package, action):
    result = run_action(package, action, root)
    assert "systemctl is unavailable" in result.stderr


@pytest.mark.parametrize("package", ["pipewire", "pipewire-pulse"])
@pytest.mark.parametrize(
    ("action", "operation"), [("post_install", "enable"), ("pre_remove", "disable")]
)
def test_systemctl_failure_is_reported_without_aborting(root, package, action, operation):
    assert BASH is not None
    tool = root / "bin/systemctl"
    tool.write_text("#!" + BASH + '\nprintf "fixture failure\\n" >&2\nexit 1\n')
    tool.chmod(0o755)
    result = run_action(package, action, root)
    assert "fixture failure" in result.stderr
    assert f"systemctl --global {operation} {package}.socket" in result.stderr


def test_upgrade_preserves_existing_socket_state_without_vercmp(root):
    for package in ("pipewire", "pipewire-pulse"):
        result = run_action(
            package,
            "post_upgrade",
            root,
            "systemctl() { echo unexpected-systemctl >&2; return 1; }",
        )
        assert result.stderr == ""


@requires_systemctl
def test_real_systemctl_enables_and_removes_sockets_offline(root):
    assert SYSTEMCTL is not None
    units = root / "usr/lib/systemd/user"
    units.mkdir(parents=True)
    prelude = 'systemctl() { "' + SYSTEMCTL + '" --root="$TEST_ROOT" "$@"; }'
    for package in ("pipewire", "pipewire-pulse"):
        (units / (package + ".socket")).write_text(
            "[Socket]\nListenStream=%t/" + package + "\n[Install]\nWantedBy=sockets.target\n"
        )
        (units / (package + ".service")).write_text("[Service]\nExecStart=/usr/bin/true\n")
        link = root / "etc/systemd/user/sockets.target.wants" / (package + ".socket")
        run_action(package, "post_install", root, prelude)
        assert link.is_symlink()
        assert link.readlink() == Path("/usr/lib/systemd/user") / (package + ".socket")
        run_action(package, "pre_remove", root, prelude)
        assert not link.is_symlink()


@requires_systemctl
def test_real_systemctl_preserves_administrator_masks(root):
    assert SYSTEMCTL is not None
    config = root / "etc/systemd/user"
    config.mkdir(parents=True)
    prelude = 'systemctl() { "' + SYSTEMCTL + '" --root="$TEST_ROOT" "$@"; }'
    for package in ("pipewire", "pipewire-pulse"):
        mask = config / (package + ".socket")
        mask.symlink_to("/dev/null")
        result = run_action(package, "post_install", root, prelude)
        assert mask.readlink() == Path("/dev/null")
        assert "could not enable" in result.stderr
        assert not (config / "sockets.target.wants" / mask.name).is_symlink()
