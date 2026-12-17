# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the vercmp-free version guards in build-time functions."""

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SYSTEM_LIBS = Path("/usr/share/containers/container-libs.version")
HERMES = ROOT / "devario-productivity/hermes-agent/PKGBUILD"
RSCODE = ROOT / "devario-development/rscode/PKGBUILD"


def bash(code, *args, cwd=None):
    return subprocess.run(
        ["bash", "-c", code, "guard", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def go_mod(version):
    return f"module fixture\n\nrequire go.podman.io/common v{version}\n"


# buildah, podman and skopeo compare go.mod against installed container-libs.
@pytest.mark.skipif(not SYSTEM_LIBS.exists(), reason="installed container-libs required")
@pytest.mark.parametrize("name", ["buildah", "podman", "skopeo"])
def test_matching_and_mismatching_container_libs(tmp_path, name):
    system = SYSTEM_LIBS.read_text().strip()
    major, minor, _ = system.split(".")
    mismatch = f"{major}.{int(minor) + 1}.0"
    recipe = ROOT / "devario-development" / name / "PKGBUILD"
    code = (
        'source "$1"; pkgbase=${pkgbase:-$pkgname}; mkdir -p "$pkgbase"; '
        'printf "%s" "$2" > "$pkgbase/go.mod"; check'
    )
    ok = bash(code, str(recipe), go_mod(system), cwd=tmp_path)
    assert ok.returncode == 0, ok.stderr
    assert ok.stderr == ""
    bad = bash(code, str(recipe), go_mod(mismatch), cwd=tmp_path)
    assert bad.returncode == 1, bad.stdout + bad.stderr
    assert "requires container-libs/common" in bad.stdout
    assert bad.stderr == ""


# containers-common compares its pinned dependents' go.mod against pkgver.
def test_matching_and_mismatching_dependents(tmp_path):
    recipe = ROOT / "devario-development/containers-common/PKGBUILD"
    probe = bash(
        'source "$1"; printf "%s %s %s %s" "$pkgver" '
        '"$_buildah_pkgver" "$_podman_pkgver" "$_skopeo_pkgver"',
        str(recipe),
    )
    assert probe.returncode == 0, probe.stderr
    pkgver, buildah, podman, skopeo = probe.stdout.split()
    major, minor, _ = pkgver.split(".")
    mismatch = f"{major}.{int(minor) + 1}.0"
    pins = {"buildah": buildah, "podman": podman, "skopeo": skopeo}
    code = 'source "$1"; check'
    for name, version in pins.items():
        directory = tmp_path / f"{name}-{version}"
        directory.mkdir()
        (directory / "go.mod").write_text(go_mod(pkgver))
    ok = bash(code, str(recipe), cwd=tmp_path)
    assert ok.returncode == 0, ok.stderr
    assert ok.stderr == ""
    (tmp_path / f"podman-{podman}" / "go.mod").write_text(go_mod(mismatch))
    bad = bash(code, str(recipe), cwd=tmp_path)
    assert bad.returncode == 1, bad.stdout + bad.stderr
    assert "requires container-libs/common" in bad.stdout
    assert bad.stderr == ""


# The uv pin guard must order versions numerically, not lexicographically.
@pytest.mark.parametrize(
    ("pin", "minimum", "trips"),
    [
        ("0.13.5", "0.13.5", False),  # equal pin is allowed
        ("0.13.6", "0.13.5", True),
        ("0.13.4", "0.13.5", False),
        ("0.13.10", "0.13.5", True),  # 10 > 5 numerically
        ("0.9.0", "0.13.5", False),  # 9 < 13 numerically
        ("0.14.0", "0.13.5", True),
    ],
)
def test_guard_trips_only_when_pin_is_newer(pin, minimum, trips):
    match = re.search(
        r'^  if \[ "\$\{uv_pin\}" != "\$\{_uvmin\}" \].*?^  fi$',
        HERMES.read_text(encoding="utf-8"),
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, "uv pin guard not found in hermes-agent PKGBUILD"
    code = "uv_pin=$1; _uvmin=$2; guard() {\n" + match.group(0) + "\n}; guard"
    result = bash(code, pin, minimum)
    assert result.returncode == (1 if trips else 0), result.stdout + result.stderr
    assert result.stderr == ""
    if trips:
        assert "raise _uvmin" in result.stdout


# The rscode Rust guard must order versions numerically, not lexicographically.
@pytest.mark.parametrize(
    ("rustver", "trips"),
    [
        ("1.100.0", False),  # equal minimum is allowed
        ("1.101.0", False),
        ("1.99.0", True),
        ("1.9.0", True),  # 9 < 100 numerically, though lexically newer
        ("1.100.1", False),
        ("2.0.0", False),
    ],
)
def test_rscode_guard_trips_only_when_toolchain_is_older(rustver, trips):
    match = re.search(
        r'^  if \[ "\$\(printf.*?^  fi$',
        RSCODE.read_text(encoding="utf-8"),
        re.MULTILINE | re.DOTALL,
    )
    assert match is not None, "rust guard not found in rscode PKGBUILD"
    code = "_rustver=$1; _rustc=$1; guard() {\n" + match.group(0) + "\n}; guard"
    result = bash(code, rustver)
    assert result.returncode == (1 if trips else 0), result.stdout + result.stderr
    if trips:
        assert "needs Rust >= 1.100.0" in result.stderr
    else:
        assert result.stderr == ""
