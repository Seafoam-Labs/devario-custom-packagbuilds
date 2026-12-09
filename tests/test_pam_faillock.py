# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise PAM's packaged lockout default without changing host authentication."""

import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "devario-core/pam"


@pytest.fixture
def stage(tmp_path):
    def run(configuration):
        root = Path(tempfile.mkdtemp(dir=tmp_path))
        (root / "faillock.conf").write_text(configuration)
        # A real ELF fixture exercises the existing ABI check. Only Meson's
        # upstream installation is mocked; the package() function runs as shipped.
        subprocess.run(
            [
                "cc",
                "-shared",
                "-fPIC",
                "-x",
                "c",
                "-",
                "-Wl,-soname,libpam.so.0",
                "-o",
                str(root / "libpam.so"),
            ],
            input="int fixture(void) { return 0; }\n",
            text=True,
            check=True,
        )
        result = subprocess.run(
            [
                "bash",
                "-euc",
                """
source "$1/PKGBUILD"
srcdir=$1
pkgdir=$2/package
fixtures=$2
cd "$srcdir"
meson() {
  install -Dm644 "$fixtures/faillock.conf" "$pkgdir/etc/security/faillock.conf"
  install -Dm755 "$fixtures/libpam.so" "$pkgdir/usr/lib/libpam.so"
  install -Dm755 /dev/null "$pkgdir/usr/bin/unix_chkpwd"
}
package
printf '%s\\n' "${backup[@]}"
""",
                "stage-pam",
                str(RECIPE),
                str(root),
            ],
            capture_output=True,
            text=True,
        )
        return result, root / "package"

    return run


def test_packaged_default_disables_lockout_and_preserves_other_settings(stage):
    configuration = "# deny = 3\n# unlock_time = 600\naudit\n"
    result, payload = stage(configuration)
    assert result.returncode == 0, result.stderr
    config = payload / "etc/security/faillock.conf"
    active = [
        line.strip()
        for line in config.read_text().splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    assert active == ["deny = 0", "audit"]
    assert "# unlock_time = 600" in config.read_text()
    assert config.stat().st_mode & 0o777 == 0o644
    assert "etc/security/faillock.conf" in result.stdout.splitlines()
    assert not (payload / "etc/pam.d").exists()


def test_changed_upstream_template_cannot_silently_restore_lockout(stage):
    result, _ = stage("# different upstream format\n# deny=3\n")
    assert result.returncode != 0


@pytest.mark.parametrize("directory", ["devario-core", "devario-installer"])
def test_metadata_keeps_backup_policy_and_base_requires_updated_pam(directory):
    metadata = (RECIPE / ".SRCINFO").read_text()
    assert "\tbackup = etc/security/faillock.conf\n" in metadata
    base = ROOT / directory / "devario-base"
    metadata = (base / ".SRCINFO").read_text()
    assert "\tdepends = pam>=1.7.3-4\n" in metadata
    result = subprocess.run(
        [
            "bash",
            "-euc",
            'source "$1"; printf "%s\\n" "${depends[@]}"',
            "base-dependencies",
            str(base / "PKGBUILD"),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    assert "pam>=1.7.3-4" in result.stdout.splitlines()
