#!/usr/bin/env python3
"""Exercise the vercmp-free version guards in build-time check() functions."""
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SYSTEM_LIBS = Path("/usr/share/containers/container-libs.version")
HERMES = ROOT / "devario-productivity/hermes-agent/PKGBUILD"


def bash(code, *args, cwd=None):
    return subprocess.run(
        ["bash", "-c", code, "guard", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
    )


def go_mod(version):
    return f"module fixture\n\nrequire go.podman.io/common v{version}\n"


class DependentChecks(unittest.TestCase):
    """buildah, podman and skopeo compare go.mod against installed container-libs."""

    @unittest.skipUnless(SYSTEM_LIBS.exists(), "installed container-libs required")
    def test_matching_and_mismatching_container_libs(self):
        system = SYSTEM_LIBS.read_text().strip()
        major, minor, _ = system.split(".")
        mismatch = f"{major}.{int(minor) + 1}.0"
        for name in ("buildah", "podman", "skopeo"):
            recipe = ROOT / "devario-development" / name / "PKGBUILD"
            code = (
                'source "$1"; pkgbase=${pkgbase:-$pkgname}; mkdir -p "$pkgbase"; '
                'printf "%s" "$2" > "$pkgbase/go.mod"; check'
            )
            with self.subTest(name=name), tempfile.TemporaryDirectory() as temporary:
                ok = bash(code, str(recipe), go_mod(system), cwd=temporary)
                self.assertEqual(ok.returncode, 0, ok.stderr)
                self.assertEqual(ok.stderr, "")
                bad = bash(code, str(recipe), go_mod(mismatch), cwd=temporary)
                self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
                self.assertIn("requires container-libs/common", bad.stdout)
                self.assertEqual(bad.stderr, "")


class ContainersCommonCheck(unittest.TestCase):
    """containers-common compares its pinned dependents' go.mod against pkgver."""

    def test_matching_and_mismatching_dependents(self):
        recipe = ROOT / "devario-development/containers-common/PKGBUILD"
        probe = bash(
            'source "$1"; printf "%s %s %s %s" "$pkgver" '
            '"$_buildah_pkgver" "$_podman_pkgver" "$_skopeo_pkgver"',
            str(recipe),
        )
        self.assertEqual(probe.returncode, 0, probe.stderr)
        pkgver, buildah, podman, skopeo = probe.stdout.split()
        major, minor, _ = pkgver.split(".")
        mismatch = f"{major}.{int(minor) + 1}.0"
        pins = {"buildah": buildah, "podman": podman, "skopeo": skopeo}
        code = 'source "$1"; check'
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name, version in pins.items():
                directory = root / f"{name}-{version}"
                directory.mkdir()
                (directory / "go.mod").write_text(go_mod(pkgver))
            ok = bash(code, str(recipe), cwd=root)
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertEqual(ok.stderr, "")
            (root / f"podman-{podman}" / "go.mod").write_text(go_mod(mismatch))
            bad = bash(code, str(recipe), cwd=root)
            self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
            self.assertIn("requires container-libs/common", bad.stdout)
            self.assertEqual(bad.stderr, "")


class HermesUvPinGuard(unittest.TestCase):
    """The uv pin guard must order versions numerically, not lexicographically."""

    def test_guard_trips_only_when_pin_is_newer(self):
        match = re.search(
            r'^  if \[ "\$\{uv_pin\}" != "\$\{_uvmin\}" \].*?^  fi$',
            HERMES.read_text(encoding="utf-8"),
            re.M | re.S,
        )
        self.assertIsNotNone(match, "uv pin guard not found in hermes-agent PKGBUILD")
        code = 'uv_pin=$1; _uvmin=$2; guard() {\n' + match.group(0) + "\n}; guard"
        cases = [
            ("0.13.5", "0.13.5", False),  # equal pin is allowed
            ("0.13.6", "0.13.5", True),
            ("0.13.4", "0.13.5", False),
            ("0.13.10", "0.13.5", True),  # 10 > 5 numerically
            ("0.9.0", "0.13.5", False),  # 9 < 13 numerically
            ("0.14.0", "0.13.5", True),
        ]
        for pin, minimum, trips in cases:
            with self.subTest(pin=pin, minimum=minimum):
                result = bash(code, pin, minimum)
                self.assertEqual(result.returncode, 1 if trips else 0,
                                 result.stdout + result.stderr)
                self.assertEqual(result.stderr, "")
                if trips:
                    self.assertIn("raise _uvmin", result.stdout)


if __name__ == "__main__":
    unittest.main()
