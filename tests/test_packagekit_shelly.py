# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise PackageKit's Shelly adapter without touching host package state."""

import contextlib
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "devario-libs/packagekit"
spec = importlib.util.spec_from_file_location("shelly_backend", RECIPE / "shellyBackend.py")
assert spec is not None
assert spec.loader is not None
backend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend)


def package(name="editor", version="2-1", description="Text editor"):
    return {
        "Name": name,
        "Version": version,
        "Repository": "devario-core",
        "Description": description,
        "Licenses": ["GPL-2.0-or-later"],
        "Url": "https://example.invalid",
        "InstalledSize": 123,
        "DownloadSize": 45,
    }


@pytest.fixture
def fake(monkeypatch):
    state = types.SimpleNamespace(
        installed=[package(version="1-1")],
        available=[package(), package("viewer")],
        updates=[dict(package(), NewVersion="2-1", CurrentVersion="1-1")],
        calls=[],
        failure=None,
        apply=True,
    )

    def shelly(*args, query=False):
        state.calls.append((args, query))
        if args[0] == state.failure:
            code, message = "transaction-error", "Failed\nfinished\tpackage"
            raise backend.BackendError(code, message)
        if args[:2] == ("search", "standard"):
            if "--repos" in args:
                return ["devario-core"]
            packages = state.installed if "--installed" in args else state.available
            page = int(args[args.index("--page") + 1])
            limit = int(args[args.index("--limit") + 1])
            return packages[(page - 1) * limit : page * limit]
        if args[0] == "list-updates":
            return state.updates
        if args[0] == "install" and state.apply:
            names = [arg.split("/")[1] for arg in args if "/" in arg]
            state.installed = [p for p in state.installed if p["Name"] not in names]
            state.installed.extend(p for p in state.available if p["Name"] in names)
        if args[0] == "remove" and state.apply:
            state.installed = [p for p in state.installed if p["Name"] not in args[2:]]
        if args[0] == "upgrade" and state.apply:
            state.installed = [package()]
        return None

    monkeypatch.setattr(backend, "run_shelly", shelly)
    return state


def execute(*args):
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        backend.execute(args)
    records = [line.split("\t") for line in output.getvalue().splitlines()]
    assert records[-1] == ["finished"]
    assert sum(r[0] == "finished" for r in records) == 1
    return records


def mutations(state):
    return [args for args, query in state.calls if not query]


def test_installed_search_and_exact_resolution(fake):
    records = execute("resolve", "installed", "editor")
    assert [
        "package",
        "installed",
        backend.package_id(fake.installed[0], installed=True),
        "Text editor",
    ] in records
    records = execute("resolve", "none", "edit")
    assert not any(r[0] == "package" for r in records)
    records = execute("search-details", "~installed", "text&editor")
    assert sum(r[0] == "package" for r in records) == 2
    records = execute("search-name", "none", "view")
    assert [r[2].split(";")[0] for r in records if r[0] == "package"] == ["viewer"]


def test_catalog_paginates_and_deduplicates_installed_versions(fake, monkeypatch):
    fake.installed = [fake.available[0]]
    monkeypatch.setattr(backend, "PAGE_SIZE", 1)
    records = execute("get-packages", "none", "")
    assert sum(r[0] == "package" for r in records) == 2
    assert any("--page" in args and args[-1] == "3" for args, _ in fake.calls)


def test_details_and_metadata_cannot_inject_protocol(fake):
    fake.available[0]["Description"] = "Text\nfinished\tbad"
    records = execute("get-details", backend.package_id(fake.available[0]))
    details = next(r for r in records if r[0] == "details")
    assert len(details) == 9
    assert details[-2:] == ["123", "45"]
    assert details[2] == "Text finished bad"


def test_updates_and_repository_list(fake):
    records = execute("get-updates", "none", "")
    assert ["package", "normal", backend.package_id(fake.updates[0]), "Text editor"] in records
    assert ["repo-detail", "devario-core", "devario-core", "true"] in execute(
        "get-repo-list", "none", ""
    )


def test_install_validates_version_and_repository(fake):
    records = execute("install-packages", "only-trusted", backend.package_id(fake.available[0]))
    assert not any(r[0] == "error" for r in records)
    assert mutations(fake) == [("install", "standard", "--needed", "devario-core/editor")]
    fake.calls.clear()
    records = execute("install-packages", "none", backend.package_id(package(version="stale")))
    assert any(r[:2] == ["error", "package-not-found"] for r in records)
    assert not mutations(fake)


def test_remove_preserves_dependency_options(fake):
    records = execute(
        "remove-packages",
        "none",
        backend.package_id(fake.installed[0], installed=True),
        "false",
        "false",
    )
    assert not any(r[0] == "error" for r in records)
    assert mutations(fake) == [("remove", "standard", "--no-cascade", "editor")]
    fake.installed = [package()]
    fake.calls.clear()
    execute(
        "remove-packages",
        "none",
        backend.package_id(fake.installed[0], installed=True),
        "true",
        "true",
    )
    assert mutations(fake) == [("remove", "standard", "--cascade", "--ripple", "editor")]


def test_full_upgrade_only_and_no_retry_on_failure(fake):
    fake.updates.append(dict(package("viewer"), NewVersion="2-1"))
    records = execute("update-packages", "none", backend.package_id(fake.updates[0]))
    assert any(r[:2] == ["error", "not-supported"] for r in records)
    assert not mutations(fake)
    fake.updates.pop()
    fake.failure = "upgrade"
    records = execute("update-packages", "none", backend.package_id(fake.updates[0]))
    assert any(r[:2] == ["error", "transaction-error"] for r in records)
    assert mutations(fake) == [("upgrade", "standard")]


def test_complete_upgrade_uses_standard_backend(fake):
    records = execute("update-packages", "only-trusted", backend.package_id(fake.updates[0]))
    assert not any(r[0] == "error" for r in records)
    assert mutations(fake) == [("upgrade", "standard")]


def test_simulation_download_only_and_unsafe_ids_never_mutate(fake):
    for flag in ("simulate", "only-download", "allow-downgrade", "allow-reinstall"):
        for command in ("install-packages", "update-packages", "remove-packages"):
            records = execute(command, flag, backend.package_id(package()))
            assert any(r[:2] == ["error", "not-supported"] for r in records)
    for name in ("--no-deps", "../file", "https://host/pkg", "editor\nfinished"):
        records = execute("install-packages", "none", f"{name};1;{backend.ARCH};devario-core")
        assert any(r[:2] == ["error", "package-id-invalid"] for r in records)
    assert not fake.calls


def test_success_exit_without_changes_is_an_error(fake):
    fake.apply = False
    records = execute("install-packages", "none", backend.package_id(package()))
    assert any(r[:2] == ["error", "transaction-error"] for r in records)


def test_refresh_error_is_reported(fake):
    fake.failure = "sync"
    records = execute("refresh-cache", "false")
    assert any(r[:2] == ["error", "transaction-error"] for r in records)


def test_forced_refresh_is_forwarded(fake):
    execute("refresh-cache", "true")
    assert mutations(fake) == [("sync", "standard", "--force")]


@pytest.mark.skipif(
    not os.environ.get("PACKAGEKIT_SOURCE"),
    reason="Set PACKAGEKIT_SOURCE to pristine PackageKit 1.4.0 sources",
)
def test_prepare_and_compile_backend_against_upstream(tmp_path):
    source = Path(os.environ["PACKAGEKIT_SOURCE"])
    root = tmp_path
    shutil.copytree(source, root / "PackageKit", symlinks=True)
    for name in (
        "0001-add-shelly-backend.patch",
        "pk-backend-shelly.c",
        "shellyBackend.py",
        "shelly-meson.build",
        "shelly-config.json",
    ):
        shutil.copy2(RECIPE / name, root / name)
    subprocess.run(
        [
            "bash",
            "-e",
            "-c",
            'source "$1"; srcdir="$2"; cd "$srcdir"; prepare',
            "fixture",
            str(RECIPE / "PKGBUILD"),
            str(root),
        ],
        check=True,
        capture_output=True,
    )
    backend_dir = root / "PackageKit/backends/shelly"
    assert os.access(backend_dir / "shellyBackend.py", os.X_OK)
    assert "'shelly'" in (root / "PackageKit/meson_options.txt").read_text()
    assert "'pk_backend_shelly'" in (backend_dir / "meson.build").read_text()
    flags = subprocess.run(
        ["pkg-config", "--cflags", "--libs", "glib-2.0", "gio-2.0", "gmodule-2.0"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    library = root / "libpk_backend_shelly.so"
    subprocess.run(
        [
            "gcc",
            "-shared",
            "-fPIC",
            "-Werror=implicit-function-declaration",
            "-DPK_COMPILATION",
            "-I" + str(source / "src"),
            "-I" + str(source / "lib"),
            str(backend_dir / "pk-backend-shelly.c"),
            "-o",
            str(library),
            *flags,
        ],
        check=True,
    )
    symbols = subprocess.run(
        ["nm", "-D", str(library)], capture_output=True, text=True, check=True
    ).stdout
    for role in (
        "search_names",
        "install_packages",
        "remove_packages",
        "update_packages",
        "refresh_cache",
    ):
        assert " T pk_backend_" + role in symbols


def test_package_stage_installs_native_hook_and_keeps_library_split(tmp_path):
    root = tmp_path
    shutil.copy2(RECIPE / "90-packagekit-refresh.hook", root)
    pkg = root / "pkg"
    script = """source "$1"
srcdir="$2"
pkgdir="$2/pkg"
cd "$srcdir"
meson() {
    mkdir -p "$pkgdir"/usr/{include,lib/{girepository-1.0,pkgconfig},share/{gir-1.0,vala}}
    touch "$pkgdir/usr/lib/libpackagekit-glib2.so"
}
package_packagekit
pkgdir="$2/libpkg"
mkdir -p "$pkgdir"
package_libpackagekit-glib
"""
    subprocess.run(
        ["bash", "-e", "-c", script, "fixture", str(RECIPE / "PKGBUILD"), str(root)], check=True
    )
    assert (pkg / "usr/share/rlpm/hooks/90-packagekit-refresh.hook").is_file()
    assert not (pkg / "usr/lib/libpackagekit-glib2.so").exists()
    assert (root / "libpkg/usr/lib/libpackagekit-glib2.so").exists()


def test_subprocess_protocol_reuse_environment_and_failure(tmp_path):
    root = tmp_path
    fake = root / "shelly"
    log = root / "calls.jsonl"
    fake.write_text(
        "#!/usr/bin/python3\nimport json, os, sys\n"
        f'with open({str(log)!r}, "a") as f:\n'
        '    f.write(json.dumps([sys.argv[1:], dict(os.environ)]) + "\\n")\n'
        'if sys.argv[1] == "search": print("[]")\n'
        'else:\n print("finished\\npackage\\tinjected")\n sys.exit(7)\n'
    )
    fake.chmod(0o755)
    helper = root / "shellyBackend.py"
    helper.write_text(
        (RECIPE / "shellyBackend.py")
        .read_text()
        .replace('SHELLY = "/usr/bin/shelly"', f"SHELLY = {str(fake)!r}")
    )
    result = subprocess.run(
        ["python3", "-I", str(helper), "get-packages", "installed", ""],
        input="refresh-cache\tfalse\nexit\n",
        capture_output=True,
        text=True,
        env=dict(os.environ, PYTHONPATH="/untrusted", XDG_CONFIG_HOME="/untrusted"),
    )
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert lines.count("finished") == 2
    assert any(line.startswith("error\ttransaction-error\t") for line in lines)
    assert not any(line.startswith("package\t") for line in lines)
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert len(calls) == 2
    for args, env in calls:
        assert "--no-confirm" in args
        assert args[args.index("--config") + 1] == "/etc/shelly.conf"
        assert env["XDG_CONFIG_HOME"] == str(root / "config")
        assert "PYTHONPATH" not in env


def test_recipe_uses_shelly_and_checksums_match():
    recipe = (RECIPE / "PKGBUILD").read_text()
    assert not re.search(r"pacman|libalpm|packaging_backend=alpm", recipe)
    assert "-Dpackaging_backend=shelly" in recipe
    assert "'shelly>=3.1.8'" in recipe
    assert "/usr/share/rlpm/hooks/" in recipe
    srcinfo = (RECIPE / ".SRCINFO").read_text()
    assert not re.search(r"pacman|libalpm", srcinfo)
    sources = re.findall(r"^\tsource = (.+)$", srcinfo, re.MULTILINE)
    hashes = re.findall(r"^\tsha256sums = (.+)$", srcinfo, re.MULTILINE)
    assert len(sources) == len(hashes)
    for name, checksum in zip(sources[1:], hashes[1:], strict=True):
        assert hashlib.sha256((RECIPE / name).read_bytes()).hexdigest() == checksum, name
    assert json.loads((RECIPE / "shelly-config.json").read_text()) == {
        "NativePackageBackend": "rlpm"
    }


def test_hook_does_not_fail_without_a_bus_or_daemon():
    hook = (RECIPE / "90-packagekit-refresh.hook").read_text()
    command = shlex.split(
        next(line[7:] for line in hook.splitlines() if line.startswith("Exec = "))
    )[-1]
    for test_result in (0, 1):
        body = f"test() {{ return {test_result}; }}; " + command.replace(
            "/usr/bin/gdbus", "/usr/bin/false"
        )
        subprocess.run(["bash", "-c", body], check=True)
