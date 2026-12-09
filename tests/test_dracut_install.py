# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the legacy hook without touching host kernels or package databases."""

import os
import subprocess
import types
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "devario-core/devario-dracut"


@pytest.fixture
def stage(tmp_path):
    root = tmp_path
    modules = root / "modules"
    boot = root / "boot"
    bin_dir = root / "bin"
    bin_dir.mkdir()
    config = root / "automation.conf"
    config.write_text("NVIDIA_EARLY_KMS=false\nAMD_EARLY_KMS=false\nINTEL_EARLY_KMS=false\n")
    script = (PACKAGE / "dracut-install").read_text()
    script = script.replace("/etc/devario-dracut.conf", str(config))
    script = script.replace("/usr/lib/modules", str(modules)).replace("/boot/", str(boot) + "/")
    helper = root / "dracut-install"
    helper.write_text(script)
    for name, body in {
        "dracut": 'printf "initramfs for %s\\n" "${*: -1}" > "${@: -2:1}"',
        "pacman": 'echo unexpected > "$TEST_ROOT/pacman-called"; exit 1',
    }.items():
        path = bin_dir / name
        path.write_text("#!/bin/bash\nset -eu\n" + body + "\n")
        path.chmod(0o755)
    env = dict(os.environ, PATH=str(bin_dir) + ":" + os.environ["PATH"], TEST_ROOT=str(root))
    return types.SimpleNamespace(
        root=root, modules=modules, boot=boot, bin=bin_dir, helper=helper, env=env
    )


def kernel(stage, version, identifier):
    tree = stage.modules / version
    tree.mkdir(parents=True)
    (tree / "pkgbase").write_text(identifier + "\n")
    (tree / "vmlinuz").write_text(version)
    return tree


def run_hook(stage, targets):
    return subprocess.run(
        ["bash", "-e", str(stage.helper)],
        input=targets,
        env=stage.env,
        text=True,
        capture_output=True,
    )


def test_lts_target_builds_without_pacman_even_without_final_newline(stage):
    tree = kernel(stage, "6.18-lts", "linux-devario-lts")
    result = run_hook(stage, str(tree / "vmlinuz").lstrip("/"))
    assert result.returncode == 0, result.stderr
    assert not (stage.root / "pacman-called").exists()
    assert (stage.boot / "vmlinuz-linux-devario-lts").read_text() == "6.18-lts"
    assert "6.18-lts" in (stage.boot / "initramfs-linux-devario-lts.img").read_text()
    assert (stage.boot / "initramfs-linux-devario-lts-fallback.img").exists()


def test_rebuild_copies_both_kernels_and_reports_incomplete_trees(stage):
    kernel(stage, "6.19-regular", "linux-devario")
    kernel(stage, "6.18-lts", "linux-devario-lts")
    stale = stage.modules / "stale"
    stale.mkdir()
    result = run_hook(stage, "usr/lib/firmware/updated-file\n")
    assert result.returncode == 0, result.stderr
    assert "missing kernel pkgbase or vmlinuz" in result.stderr
    for identifier in ("linux-devario", "linux-devario-lts"):
        assert (stage.boot / f"vmlinuz-{identifier}").is_file()
        assert (stage.boot / f"initramfs-{identifier}.img").is_file()
    assert not (stage.root / "pacman-called").exists()


def test_invalid_metadata_cannot_be_used_as_an_output_path(stage):
    tree = kernel(stage, "6.18-lts", "../../escape")
    result = run_hook(stage, str(tree / "vmlinuz").lstrip("/") + "\n")
    assert result.returncode != 0
    assert "Invalid kernel metadata" in result.stderr
    assert not stage.boot.exists()


def test_rebuild_uses_native_boot_workflow_when_available(stage):
    native = stage.bin / "boot-update"
    native.write_text("#!/bin/bash\necho native-workflow\n")
    native.chmod(0o755)
    script = (PACKAGE / "dracut-rebuild").read_text()
    script = script.replace("$EUID", "0").replace("/usr/lib/devario/boot-update", str(native))
    helper = stage.root / "dracut-rebuild"
    helper.write_text(script)
    result = subprocess.run(["bash", str(helper)], env=stage.env, text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "native-workflow"
