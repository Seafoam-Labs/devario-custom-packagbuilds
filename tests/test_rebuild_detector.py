# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the rebuild-detector shelly-query helper against a fixture database."""

import importlib.machinery
import importlib.util
import io
import tarfile
from contextlib import redirect_stdout
from pathlib import Path

import pytest

LOADER = importlib.machinery.SourceFileLoader(
    "query",
    str(Path(__file__).resolve().parents[1] / "devario-development/rebuild-detector/shelly-query"),
)
SPEC = importlib.util.spec_from_loader(LOADER.name, LOADER)
assert SPEC is not None
q = importlib.util.module_from_spec(SPEC)
LOADER.exec_module(q)


@pytest.fixture
def database(tmp_path, monkeypatch):
    root = tmp_path
    (root / "local/libfoo-1").mkdir(parents=True)
    (root / "local/app-1").mkdir()
    (root / "sync").mkdir()
    (root / "local/libfoo-1/desc").write_text(
        "%NAME%\nlibfoo\n\n%VERSION%\n1-1\n\n%PROVIDES%\nlibfoo.so=1-64\n"
    )
    (root / "local/libfoo-1/files").write_text("%FILES%\nusr/lib/\nusr/lib/libfoo.so.1\n")
    (root / "local/app-1/desc").write_text(
        "%NAME%\napp\n\n%VERSION%\n2-1\n\n%DEPENDS%\nlibfoo.so=1-64\n"
    )
    (root / "local/app-1/files").write_text("%FILES%\nusr/bin/app\nusr/share/a file\n")
    (root / "mirror").write_text("Server = file:///srv/repo\n")
    (root / "shelly.conf").write_text(
        f"[options]\nDBPath = {root}\n[devario-core]\nInclude = {root}/mirror\n"
    )
    with tarfile.open(root / "sync/devario-core.db", "w:gz") as t:
        b = b"%NAME%\nlibfoo\n\n%VERSION%\n1-1\n"
        m = tarfile.TarInfo("libfoo-1/desc")
        m.size = len(b)
        t.addfile(m, io.BytesIO(b))
    monkeypatch.setenv("DEVARIO_REBUILD_CONFIG", str(root / "shelly.conf"))


def query(*args):
    out = io.StringIO()
    with redirect_stdout(out):
        rc = q.main(list(args))
    return rc, out.getvalue().splitlines()


@pytest.mark.usefixtures("database")
def test_names():
    assert query("-Qq") == (0, ["app", "libfoo"])


@pytest.mark.usefixtures("database")
def test_files_spaces():
    assert query("-Qql", "app") == (0, ["/usr/bin/app", "/usr/share/a file"])


@pytest.mark.usefixtures("database")
def test_owner():
    assert query("-Qqo", "/usr/lib/libfoo.so.1") == (0, ["libfoo"])


@pytest.mark.usefixtures("database")
def test_directory_owner():
    assert query("-Qqo", "/usr/lib/") == (0, ["libfoo"])


@pytest.mark.usefixtures("database")
def test_reverse_virtual_dependency():
    assert query("tree", "-rud1", "libfoo") == (0, ["libfoo", "app"])


@pytest.mark.usefixtures("database")
def test_foreign():
    assert query("-Qqm") == (0, ["app"])


@pytest.mark.usefixtures("database")
def test_sync():
    assert query("-Sl", "__checkrebuild-reserved__", "devario-core") == (
        0,
        ["devario-core libfoo 1-1"],
    )


@pytest.mark.usefixtures("database")
def test_config_include():
    assert query("config", "--repo=devario-core", "Server") == (0, ["file:///srv/repo"])


@pytest.mark.usefixtures("database")
def test_missing_package():
    with pytest.raises(ValueError, match="Package is not installed: absent"):
        query("-Qql", "absent")
