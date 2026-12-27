# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard scripts/make_wifi_usb.py's package resolution, payload, and device guards."""

from __future__ import annotations

import contextlib
import dataclasses
import hashlib
import importlib.util
import io
import json
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "make_wifi_usb.py"


def load_module() -> Any:
    """Import the script by path; scripts/ is not a package."""
    spec = importlib.util.spec_from_file_location("make_wifi_usb", SCRIPT)
    if spec is None or spec.loader is None:
        msg = f"cannot load {SCRIPT}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = load_module()


def run_cli(*args: str) -> tuple[int, str, str]:
    """Call main() in-process and capture both streams and the exit status."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        try:
            code = tool.main(list(args))
        except SystemExit as exit_error:
            code = int(exit_error.code or 0)
    return code, stdout.getvalue(), stderr.getvalue()


def make_archive(directory: Path, package: Any, *, pkgname: str | None = None) -> Path:
    """Create a readable fake package archive with a .PKGINFO member."""
    path = directory / package.filename
    path.parent.mkdir(parents=True, exist_ok=True)
    info = (
        f"pkgname = {pkgname or package.name}\npkgver = {package.version}\narch = {package.arch}\n"
    ).encode()
    with tarfile.open(path, "w:gz") as tar:
        member = tarfile.TarInfo(".PKGINFO")
        member.size = len(info)
        tar.addfile(member, io.BytesIO(info))
    return path


def with_archive_digest(package: Any, archive: Path) -> Any:
    """Return a copy of package pinning the fake archive's SHA-256."""
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    return dataclasses.replace(package, sha256=digest)


def test_help() -> None:
    code, stdout, _ = run_cli("--help")
    assert code == 0
    assert "target" in stdout
    assert "--format" in stdout
    assert "--with-regdb" in stdout


def test_directory_payload_with_local_archive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = make_archive(tmp_path / "incoming", tool.WIFI_DRIVER)
    # The Arch signature sits beside the source archive but must not be copied.
    archive.with_name(archive.name + ".sig").write_bytes(b"arch-signature")
    package = with_archive_digest(tool.WIFI_DRIVER, archive)
    monkeypatch.setattr(tool, "WIFI_DRIVER", package)
    target = tmp_path / "usb"
    target.mkdir()

    code, stdout, stderr = run_cli("--archive", str(archive), str(target))

    assert code == 0, stderr
    payload = target / "devario-wifi"
    assert (payload / package.filename).read_bytes() == archive.read_bytes()
    assert not (payload / f"{package.filename}.sig").exists()
    script = payload / "install-wifi-driver.sh"
    assert script.is_file()
    assert script.stat().st_mode & stat.S_IXUSR
    script_text = script.read_text()
    assert "shelly install standard" in script_text
    assert "dkms autoinstall" in script_text
    assert subprocess.run(["bash", "-n", str(script)], check=False).returncode == 0
    assert package.filename in (payload / "README.txt").read_text()
    manifest = json.loads((payload / "manifest.json").read_text())
    assert manifest["schemaVersion"] == 1
    assert manifest["packages"][0]["filename"] == package.filename
    assert manifest["packages"][0]["signed"] is False
    assert manifest["packages"][0]["signature"] is None
    assert "Created" in stdout

    # Re-running replaces the tool-created payload directory.
    code, _, stderr = run_cli("--archive", str(archive), str(target))
    assert code == 0, stderr
    assert (payload / "install-wifi-driver.sh").is_file()


def test_refuses_unmanaged_existing_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = make_archive(tmp_path / "incoming", tool.WIFI_DRIVER)
    monkeypatch.setattr(tool, "WIFI_DRIVER", with_archive_digest(tool.WIFI_DRIVER, archive))
    target = tmp_path / "usb"
    payload = target / "devario-wifi"
    payload.mkdir(parents=True)
    keep = payload / "keep.txt"
    keep.write_text("keep")

    code, _, stderr = run_cli("--archive", str(archive), str(target))

    assert code == 1
    assert "Refusing to replace" in stderr
    assert keep.read_text() == "keep"


def test_rejects_archive_hash_mismatch(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = make_archive(tmp_path / "incoming", tool.WIFI_DRIVER)
    package = dataclasses.replace(tool.WIFI_DRIVER, sha256="0" * 64)
    monkeypatch.setattr(tool, "WIFI_DRIVER", package)
    target = tmp_path / "usb"
    target.mkdir()

    code, _, stderr = run_cli("--archive", str(archive), str(target))

    assert code == 1
    assert "SHA-256 mismatch" in stderr
    assert not (target / "devario-wifi").exists()


def test_rejects_wrong_package_metadata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    archive = make_archive(
        tmp_path / "incoming",
        tool.WIFI_DRIVER,
        pkgname="something-else",
    )
    monkeypatch.setattr(tool, "WIFI_DRIVER", with_archive_digest(tool.WIFI_DRIVER, archive))
    target = tmp_path / "usb"
    target.mkdir()

    code, _, stderr = run_cli("--archive", str(archive), str(target))

    assert code == 1
    assert "Unexpected pkgname" in stderr
    assert not (target / "devario-wifi").exists()


def test_with_regdb_uses_cached_signed_packages(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cache = tmp_path / "cache"
    target = tmp_path / "usb"
    target.mkdir()
    driver_archive = make_archive(cache, tool.WIFI_DRIVER)
    driver = with_archive_digest(tool.WIFI_DRIVER, driver_archive)
    regdb: list[Any] = []
    for original in tool.REGDB_PACKAGES:
        archive = make_archive(cache, original)
        archive.with_name(archive.name + ".sig").write_bytes(b"devario-signature")
        regdb.append(with_archive_digest(original, archive))
    monkeypatch.setattr(tool, "WIFI_DRIVER", driver)
    monkeypatch.setattr(tool, "REGDB_PACKAGES", tuple(regdb))

    code, _, stderr = run_cli("--with-regdb", "--cache", str(cache), str(target))

    assert code == 0, stderr
    payload = target / "devario-wifi"
    for package in (driver, *regdb):
        assert (payload / package.filename).is_file()
    assert (payload / f"{regdb[0].filename}.sig").is_file()
    assert (payload / f"{regdb[1].filename}.sig").is_file()
    assert not (payload / f"{driver.filename}.sig").exists()
    manifest = json.loads((payload / "manifest.json").read_text())
    names = [entry["name"] for entry in manifest["packages"]]
    signed = [entry["signed"] for entry in manifest["packages"]]
    assert names == ["broadcom-wl-dkms", "iw", "wireless-regdb"]
    assert signed == [False, True, True]


def test_download_requires_https(tmp_path: Path) -> None:
    with pytest.raises(tool.UsbToolError, match="non-HTTPS"):
        tool.download("http://example.invalid/pkg.pkg.tar.zst", tmp_path / "pkg")


def test_format_requires_yes(tmp_path: Path) -> None:
    code, _, stderr = run_cli("--format", str(tmp_path))
    assert code == 2
    assert "--yes" in stderr


def test_yes_requires_format(tmp_path: Path) -> None:
    code, _, stderr = run_cli("--yes", str(tmp_path))
    assert code == 2
    assert "--format" in stderr


def test_format_requires_root(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tool.os, "geteuid", lambda: 1000)
    code, _, stderr = run_cli("--format", "--yes", str(tmp_path / "sdb"))
    assert code == 1
    assert "requires root" in stderr


def test_block_device_requires_format(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tool, "is_block_device", lambda _path: True)
    code, _, stderr = run_cli(str(tmp_path / "sdb"))
    assert code == 1
    assert "block device" in stderr


def fake_lsblk_factory(
    rows: str,
    removable: str,
) -> Any:
    """Return a fake execute() that serves lsblk output."""

    def fake_execute(
        command: Sequence[str],
        *,
        check: bool = True,
    ) -> subprocess.CompletedProcess[str]:
        del check
        if "PATH,TYPE,MOUNTPOINT" in command:
            return subprocess.CompletedProcess(command, 0, rows, "")
        if "RM" in command:
            return subprocess.CompletedProcess(command, 0, removable, "")
        msg = f"unexpected command: {command}"
        raise AssertionError(msg)

    return fake_execute


def test_validate_block_device_rejects_mounted_partition(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tool, "is_block_device", lambda _path: True)
    fake = fake_lsblk_factory("/dev/sdb disk \n/dev/sdb1 part /media/usb\n", "1\n")
    monkeypatch.setattr(tool, "execute", fake)
    with pytest.raises(tool.UsbToolError, match="Unmount"):
        tool.validate_block_device(Path("/dev/sdb"), force=False)


@pytest.mark.parametrize(
    ("removable", "force", "accepted"),
    [
        ("1\n", False, True),
        ("0\n", False, False),
        ("0\n", True, True),
    ],
)
def test_validate_block_device_removable_guard(
    monkeypatch: pytest.MonkeyPatch,
    removable: str,
    *,
    force: bool,
    accepted: bool,
) -> None:
    monkeypatch.setattr(tool, "is_block_device", lambda _path: True)
    fake = fake_lsblk_factory("/dev/sdb disk\n/dev/sdb1 part \n", removable)
    monkeypatch.setattr(tool, "execute", fake)
    if accepted:
        tool.validate_block_device(Path("/dev/sdb"), force=force)
    else:
        with pytest.raises(tool.UsbToolError, match="not reported as removable"):
            tool.validate_block_device(Path("/dev/sdb"), force=force)


@pytest.mark.parametrize(
    ("device", "expected"),
    [
        ("/dev/sdb", "/dev/sdb1"),
        ("/dev/nvme0n1", "/dev/nvme0n1p1"),
    ],
)
def test_partition_path(device: str, expected: str) -> None:
    assert tool.partition_path(Path(device)) == Path(expected)
