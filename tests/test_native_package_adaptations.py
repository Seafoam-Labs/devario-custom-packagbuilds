# SPDX-License-Identifier: GPL-3.0-or-later
"""Native adaptation fixtures. Set DEVARIO_REFLECTOR_ARCHIVE to reflector-2023.tar.xz."""

import copy
import hashlib
import importlib.util
import json
import os
import subprocess
import tarfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "audits/application-expansion-2026-10-08"

requires_reflector = pytest.mark.skipif(
    not (
        os.environ.get("DEVARIO_REFLECTOR_ARCHIVE") and (AUDIT / "repository-catalog.json").exists()
    ),
    reason="Set DEVARIO_REFLECTOR_ARCHIVE and "
    "audits/application-expansion-2026-10-08/repository-catalog.json",
)


def test_selection_and_compatibility_alias(tmp_path):
    recipe = ROOT / "devario-libs/java-common"
    stage = tmp_path
    subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; srcdir="$2"; pkgdir="$3"; cd "$srcdir"; package_java-runtime-common',
            "fixture",
            str(recipe / "PKGBUILD"),
            str(recipe),
            str(stage),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert (stage / "usr/bin/archlinux-java").readlink() == Path("devario-java")
    jvm = stage / "usr/lib/jvm"
    for name in ("java-17-openjdk", "java-21-openjdk"):
        binary = jvm / name / "bin/java"
        binary.parent.mkdir(parents=True)
        binary.write_text("#!/bin/sh\nexit 0\n")
        binary.chmod(0o755)
    code = """helper=$1; fixture=$2; set -- help
source "$helper" >/dev/null
JVM_DIR=$fixture; DEFAULT_PATH=$fixture/default; DEFAULT_PATH_JRE=$fixture/default-runtime
cd "$fixture"
do_set java-21-openjdk
do_get
do_set java-17-openjdk
do_get
do_unset
"""
    result = subprocess.run(
        ["bash", "-c", code, "fixture", str(stage / "usr/bin/devario-java"), str(jvm)],
        check=True,
        capture_output=True,
        text=True,
    )
    assert result.stdout.splitlines() == ["java-21-openjdk", "java-17-openjdk"]
    assert not (jvm / "default").is_symlink()


@pytest.fixture(scope="module")
def reflector(tmp_path_factory):
    archive = Path(os.environ["DEVARIO_REFLECTOR_ARCHIVE"])
    assert hashlib.sha512(archive.read_bytes()).hexdigest() == (
        "11aec550c15080695525409f11eae6d4b545df8b37a8e0727de939eefec2b2fa"
        "6aa95c5c3500a6c8a940b6060cdaf2526430ed47e01a3c6f098e1b77189eb479"
    )
    temp = tmp_path_factory.mktemp("reflector")
    with tarfile.open(archive) as source:
        source.extractall(temp, filter="data")
    source = temp / "reflector-2023"
    recipe = ROOT / "devario-utilities/reflector"
    for patch in ("mp-fork.patch", "devario-catalog.patch"):
        subprocess.run(
            ["patch", "--batch", "-p1", "-i", str(recipe / patch)],
            cwd=source,
            check=True,
            capture_output=True,
        )
    spec = importlib.util.spec_from_file_location("native_reflector", source / "Reflector.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    catalog = json.loads((AUDIT / "repository-catalog.json").read_text())
    return types.SimpleNamespace(module=module, source=source, catalog=catalog)


@requires_reflector
def test_catalog_to_native_mirrorlist(reflector):
    status = reflector.module.devario_catalog_status(reflector.catalog)
    mirrors = list(reflector.module.MirrorStatusFilter().filter_mirrors(status["urls"]))
    assert len(mirrors) == 1
    status["urls"] = mirrors
    text = reflector.module.format_mirrorlist(status, 0)
    assert "Server = https://mirrors.seafoam-labs.org/$repo/$arch" in text
    assert "/os/" not in text
    assert "Arch Linux" not in text


@requires_reflector
def test_rejects_foreign_status_format(reflector):
    with pytest.raises(reflector.module.MirrorStatusError):
        reflector.module.devario_catalog_status({"urls": []})


@requires_reflector
def test_rejects_incomplete_shared_root(reflector):
    catalog = copy.deepcopy(reflector.catalog)
    next(e for e in catalog if e["syncPrefix"] == "devario-core")["serverUrl"] = (
        "https://other.example/devario-core/$arch"
    )
    with pytest.raises(reflector.module.MirrorStatusError):
        reflector.module.devario_catalog_status(catalog)


@requires_reflector
def test_rejects_insecure_servers(reflector):
    catalog = copy.deepcopy(reflector.catalog)
    entry = next(e for e in catalog if e["syncPrefix"] == "devario-core")
    entry["serverUrl"] = entry["serverUrl"].replace("https:", "http:")
    with pytest.raises(reflector.module.MirrorStatusError):
        reflector.module.devario_catalog_status(catalog)


@requires_reflector
def test_rejects_unavailable_geographic_measurements(reflector):
    status = reflector.module.devario_catalog_status(reflector.catalog)
    with pytest.raises(reflector.module.MirrorStatusError):
        list(reflector.module.MirrorStatusFilter(countries=["US"]).filter_mirrors(status["urls"]))


@requires_reflector
def test_service_uses_native_paths(reflector):
    service = (reflector.source / "reflector.service").read_text()
    config = (reflector.source / "reflector.conf").read_text()
    assert "ReadWritePaths=/etc/shelly.d" in service
    assert "--save /etc/shelly.d/mirrorlist" in config
    assert "/etc/pacman" not in service + config
