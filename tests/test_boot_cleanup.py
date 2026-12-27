# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise stale Devario boot artifact cleanup without touching the host."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=["devario-core/devario-boot", "devario-installer/devario-boot"])
def package(request):
    return ROOT / request.param


def kernel(modules: Path, release: str, identifier: str) -> None:
    tree = modules / release
    tree.mkdir(parents=True)
    (tree / "devario-kernel").write_text(
        f"version={release}\nimage=vmlinuz\nid={identifier}\n"
    )
    (tree / "vmlinuz").write_text(release)


def artifacts(boot: Path, identifier: str) -> None:
    (boot / f"vmlinuz-{identifier}").write_text("kernel")
    (boot / f"initramfs-{identifier}.img").write_text("initramfs")
    (boot / f"initramfs-{identifier}-fallback.img").write_text("fallback")
    efi = boot / "EFI/Linux"
    efi.mkdir(parents=True, exist_ok=True)
    (efi / f"{identifier}.efi").write_text("uki")
    recovery = boot / "devario-recovery" / identifier
    recovery.mkdir(parents=True)
    (recovery / f"vmlinuz-{identifier}").write_text("old kernel")
    (recovery / f"initramfs-{identifier}.img").write_text("old initramfs")


def run_boot_update(
    root: Path,
    package: Path,
    *,
    initramfs_status: int = 0,
    systemd_status: int = 0,
) -> subprocess.CompletedProcess:
    helper = root / "helper"
    helper.mkdir()
    shutil.copy2(package / "boot-update", helper / "boot-update")
    shutil.copy2(package / "kernel.sh", helper / "kernel.sh")
    script = (helper / "boot-update").read_text()
    modules_assignment = "modules_root=/usr/lib/modules"
    prune_call = 'devario_kernel_prune "$modules_root" /boot'
    assert script.count(modules_assignment) == 1
    assert script.count(prune_call) == 1
    script = script.replace(modules_assignment, f"modules_root={root / 'modules'}")
    script = script.replace(
        prune_call,
        f'devario_kernel_prune "$modules_root" {root / "boot"}',
    )
    (helper / "boot-update").write_text(script)
    (helper / "initramfs-update").write_text(
        "#!/bin/bash\nexit \"${INITRAMFS_STATUS:-0}\"\n"
    )
    (helper / "systemd-boot-update").write_text(
        "#!/bin/bash\n"
        "printf '%s\\n' \"$*\" >> \"$STAGE/calls\"\n"
        "if [[ \"${1:-}\" == --install ]]; then exit \"${SYSTEMD_STATUS:-0}\"; fi\n"
        "exit 0\n"
    )
    for name in ("initramfs-update", "systemd-boot-update"):
        (helper / name).chmod(0o755)
    env = dict(
        os.environ,
        STAGE=str(root),
        INITRAMFS_STATUS=str(initramfs_status),
        SYSTEMD_STATUS=str(systemd_status),
    )
    return subprocess.run(
        ["bash", str(helper / "boot-update"), "--install"],
        env=env,
        text=True,
        capture_output=True,
    )


def test_successful_update_prunes_only_stale_devario_artifacts(tmp_path, package):
    modules = tmp_path / "modules"
    boot = tmp_path / "boot"
    boot.mkdir()
    kernel(modules, "7.3.5-devario-3.1", "linux-devario")
    kernel(modules, "7.3.5-devario-lts-1.1", "linux-devario-lts")
    artifacts(boot, "linux-devario")
    artifacts(boot, "linux-devario-lts")
    artifacts(boot, "linux-devario-llm")
    artifacts(boot, "custom-kernel")

    result = run_boot_update(tmp_path, package)

    assert result.returncode == 0, result.stderr
    assert not (boot / "vmlinuz-linux-devario-llm").exists()
    assert not (boot / "initramfs-linux-devario-llm.img").exists()
    assert not (boot / "initramfs-linux-devario-llm-fallback.img").exists()
    assert not (boot / "EFI/Linux/linux-devario-llm.efi").exists()
    assert not (boot / "devario-recovery/linux-devario-llm").exists()
    for identifier in ("linux-devario", "linux-devario-lts", "custom-kernel"):
        assert (boot / f"vmlinuz-{identifier}").is_file()
        assert (boot / f"initramfs-{identifier}.img").is_file()
        assert (boot / f"initramfs-{identifier}-fallback.img").is_file()
        assert (boot / "devario-recovery" / identifier).is_dir()
        assert (boot / "EFI/Linux" / f"{identifier}.efi").is_file()


@pytest.mark.parametrize("failed_step", ["initramfs", "systemd"])
def test_failed_update_preserves_recovery_artifacts(tmp_path, package, failed_step):
    modules = tmp_path / "modules"
    boot = tmp_path / "boot"
    boot.mkdir()
    kernel(modules, "7.3.5-devario-3.1", "linux-devario")
    artifacts(boot, "linux-devario")
    artifacts(boot, "linux-devario-llm")

    result = run_boot_update(
        tmp_path,
        package,
        initramfs_status=int(failed_step == "initramfs"),
        systemd_status=int(failed_step == "systemd"),
    )

    assert result.returncode != 0
    assert (boot / "vmlinuz-linux-devario-llm").is_file()
    assert (boot / "devario-recovery/linux-devario-llm").is_dir()
    assert (boot / "vmlinuz-linux-devario").is_file()
    assert (boot / "initramfs-linux-devario.img").is_file()
    assert (boot / "devario-recovery/linux-devario").is_dir()


@pytest.mark.parametrize("subdirectory", ["EFI/Linux", "devario-recovery"])
def test_symlinked_boot_subdirectory_is_not_followed(tmp_path, package, subdirectory):
    modules = tmp_path / "modules"
    boot = tmp_path / "boot"
    boot.mkdir()
    kernel(modules, "7.3.5-devario-3.1", "linux-devario")
    external = tmp_path / "external"
    external.mkdir()
    protected = external / (
        "linux-devario-llm.efi"
        if subdirectory == "EFI/Linux"
        else "linux-devario-llm/keep"
    )
    protected.parent.mkdir(parents=True, exist_ok=True)
    protected.write_text("keep")
    link = boot / subdirectory
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(external, target_is_directory=True)

    result = run_boot_update(tmp_path, package)

    assert result.returncode != 0
    assert protected.read_text() == "keep"
