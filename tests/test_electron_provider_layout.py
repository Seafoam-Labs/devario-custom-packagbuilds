# SPDX-License-Identifier: GPL-3.0-or-later
"""Prove the two Electron 44 providers publish the same tree.

`devario-libs/electron44` builds Electron from Chromium sources; `devario-libs/electron44-bin`
unpacks the dist.zip upstream ships. Application recipes reach the runtime through paths only —
`/usr/lib/electronNN/version`, `ELECTRON_OVERRIDE_DIST_PATH=/usr/lib/electronNN`,
`-c.electronDist=/usr/lib/electronNN`, `/usr/bin/electronNN`, and a setuid `chrome-sandbox` — so a
consumer flips `_electron` between the two providers only while both lay down the same files. This
unpacks one payload fixture through each recipe's packaging functions and diffs the results. No
Chromium build, download, or root is involved.

Every version-shaped string comes off the recipes, so bumping either one moves the fixture with it
instead of breaking it: `pkgver`, the runtime name, and the archive names `prepare()` unpacks are
read by sourcing the PKGBUILD the way makepkg does. That leaves the comparisons below free to fail
only on real layout drift.
"""

import filecmp
import hashlib
import os
import shutil
import subprocess
import tempfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_RECIPE = ROOT / "devario-libs/electron44/PKGBUILD"
BIN_RECIPE = ROOT / "devario-libs/electron44-bin/PKGBUILD"
BIN_SRCINFO = ROOT / "devario-libs/electron44-bin/.SRCINFO"
CARCH = "x86_64"


def _variable(recipe: Path, name: str) -> str:
    """Read one PKGBUILD variable the way makepkg does: source the recipe, then expand it.

    Needed because the -bin recipe composes `pkgver` from `_major` and `_subver`, so the literal
    right-hand side of the assignment is not the version the recipe runs with.
    """
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; printf "%s" "${!2}"', "electron-layout", str(recipe), name],
        check=False,
        capture_output=True,
        text=True,
    )
    message = f"{recipe.name}: no ${name}: {result.stderr.strip()}"
    assert result.returncode == 0, message
    assert result.stdout, message
    return result.stdout


# The runtime name both providers must agree on, and the versions each recipe carries.
RUNTIME = _variable(BIN_RECIPE, "_runtime")
BIN_PKGVER = _variable(BIN_RECIPE, "pkgver")
SOURCE_PKGVER = _variable(SOURCE_RECIPE, "pkgver")

# Payload members app recipes and Electron itself touch, plus extras that must survive the
# wholesale copy. The setuid bit is set by each recipe, not carried in the archive.
PAYLOAD: dict[str, str] = {
    "electron": "ELF\n",
    "version": f"{BIN_PKGVER}\n",
    "chrome-sandbox": "sandbox\n",
    "chrome_crashpad_handler": "crashpad\n",
    "libffmpeg.so": "ffmpeg\n",
    "LICENSE": "MIT\n",
    "LICENSES.chromium.html": "BSD\n",
    "resources/default_app.asar": "asar\n",
    "locales/en-US.pak": "pak\n",
}
CHROMEDRIVER: dict[str, str] = {
    "chromedriver": "CD\n",
    "LICENSE": "CDLIC\n",
    "chromedriver.debug": "blob\n",
}

# Archives named exactly as the -bin recipe's source array names them; prepare() opens these.
DIST_ARCHIVE = f"{RUNTIME}-{BIN_PKGVER}-{CARCH}.zip"
CHROMEDRIVER_ARCHIVE = f"{RUNTIME}-chromedriver-{BIN_PKGVER}-{CARCH}.zip"

# Executables in the fixture, which need a mode the recipes can find and keep.
_EXECUTABLES = (
    "electron",
    "chrome-sandbox",
    "chromedriver",
    "chrome_crashpad_handler",
    "libffmpeg.so",
)


def _archive(archive: Path, files: dict[str, str]) -> None:
    """Pack files into archive, the way upstream packs dist.zip."""
    with tempfile.TemporaryDirectory(prefix="devario-electron-fixture-") as staging:
        root = Path(staging)
        for name, body in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body)
            if name.rsplit("/", 1)[-1] in _EXECUTABLES:
                path.chmod(0o755)
        subprocess.run(
            ["bsdtar", "-a", "-cf", str(archive), "-C", str(root), "."],
            check=True,
        )


def _package(recipe: Path, pkgname: str, srcdir: Path, pkgdir: Path, *functions: str) -> None:
    """Run recipe functions the way makepkg does: sourced, with pkgname and pkgdir set."""
    result = subprocess.run(
        [
            "bash",
            "-ec",
            (
                'set -euo pipefail\nsource "$1"\ncd "$3"\n'
                'export srcdir="$3" pkgdir="$4"\npkgname="$2"\n'
                'for fn in "${@:5}"; do "$fn"; done'
            ),
            "bash",
            str(recipe),
            pkgname,
            str(srcdir),
            str(pkgdir),
            *functions,
        ],
        check=False,
        capture_output=True,
        text=True,
        env={**os.environ, "CARCH": CARCH},
    )
    assert result.returncode == 0, (
        f"{recipe} {' '.join(functions)} as {pkgname} failed:\n{result.stderr}"
    )


def _tree(pkgdir: Path, prefix: str) -> dict[str, tuple[str, str]]:
    """Describe every file under pkgdir/prefix as a symlink target or a mode and digest."""
    root = pkgdir / prefix
    entries: dict[str, tuple[str, str]] = {}
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        relative = path.relative_to(pkgdir).as_posix()
        if path.is_symlink():
            entries[relative] = ("link", str(path.readlink()))
        else:
            mode = path.stat().st_mode & 0o7777
            entries[relative] = (oct(mode), hashlib.sha256(path.read_bytes()).hexdigest())
    return entries


def _without_licenses(paths: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
    """Drop the license symlinks, which differ by package name rather than by provider."""
    return {path: detail for path, detail in paths.items() if "licenses/" not in path}


def _srcinfo_fields(path: Path) -> dict[str, list[str]]:
    """Collect .SRCINFO values per key across every pkgname block it carries."""
    fields: dict[str, list[str]] = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.strip().partition(" = ")
        if separator:
            fields.setdefault(key, []).append(value)
    return fields


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


@pytest.fixture(scope="module")
def layout(tmp_path_factory):
    """Shared fixtures: one srcdir with the payload archives, one pkgdir per recipe."""
    work = tmp_path_factory.mktemp("electron")
    srcdir = work / "src"
    (srcdir / "src/out/Release").mkdir(parents=True)
    _archive(srcdir / "src/out/Release/dist.zip", PAYLOAD)
    # The icon lives in the Electron checkout the source recipe builds in $srcdir/src.
    (srcdir / "src/electron/default_app").mkdir(parents=True)
    (srcdir / "src/electron/default_app/icon.png").write_text("PNG\n")
    _archive(srcdir / DIST_ARCHIVE, PAYLOAD)
    _archive(srcdir / CHROMEDRIVER_ARCHIVE, CHROMEDRIVER)
    shutil.copy2(BIN_RECIPE.parent / "electron-launcher.sh", srcdir)
    # The source recipe rewrites @ELECTRON@ in its prepare(), which builds Chromium.
    launcher = (srcdir / "electron-launcher.sh").read_text()
    (srcdir / "electron-launcher.sh").write_text(launcher.replace("@ELECTRON@", RUNTIME))

    prebuilt = work / "pkg-prebuilt"
    prebuilt_driver = work / "pkg-prebuilt-driver"
    source = work / "pkg-source"
    for directory in (prebuilt, prebuilt_driver, source):
        directory.mkdir()
    _package(BIN_RECIPE, f"{RUNTIME}-bin", srcdir, prebuilt, "prepare", f"package_{RUNTIME}-bin")
    _package(
        BIN_RECIPE,
        f"{RUNTIME}-bin-chromedriver",
        srcdir,
        prebuilt_driver,
        f"package_{RUNTIME}-bin-chromedriver",
    )
    _package(SOURCE_RECIPE, RUNTIME, srcdir, source, "package")
    return types.SimpleNamespace(
        srcdir=srcdir, prebuilt=prebuilt, prebuilt_driver=prebuilt_driver, source=source
    )


def test_both_recipes_publish_the_same_runtime_name():
    # Every path comparison below assumes one runtime name; a bump that moves only one
    # recipe would otherwise silently compare electronNN against electronMM.
    assert _variable(SOURCE_RECIPE, "pkgname") == RUNTIME


def test_payload_tree_matches_the_source_recipe_byte_for_byte(layout):
    prebuilt = _tree(layout.prebuilt, f"usr/lib/{RUNTIME}")
    source = _tree(layout.source, f"usr/lib/{RUNTIME}")
    assert prebuilt
    assert prebuilt == source


def test_sandbox_helper_stays_setuid_in_both_providers(layout):
    for pkgdir in (layout.prebuilt, layout.source):
        helper = pkgdir / f"usr/lib/{RUNTIME}/chrome-sandbox"
        assert helper.stat().st_mode & 0o4000, f"no setuid bit in {pkgdir.name}"


def test_launcher_matches_the_source_recipe(layout):
    prebuilt = layout.prebuilt / f"usr/bin/{RUNTIME}"
    source = layout.source / f"usr/bin/{RUNTIME}"
    assert prebuilt.read_bytes() == source.read_bytes()
    assert b"@ELECTRON@" not in prebuilt.read_bytes()
    assert f"name={RUNTIME}".encode() in prebuilt.read_bytes()
    assert b"/usr/lib/${name}/electron" in prebuilt.read_bytes()


def test_license_entries_are_relative_links_into_the_payload(layout):
    for pkgdir, package in ((layout.prebuilt, f"{RUNTIME}-bin"), (layout.source, RUNTIME)):
        licenses = pkgdir / "usr/share/licenses" / package
        names = sorted(p.name for p in licenses.iterdir())
        assert names == ["LICENSE", "LICENSES.chromium.html"]
        for name in names:
            link = licenses / name
            assert link.is_symlink(), f"{link} is not a symlink"
            assert (link.parent / link.readlink()).is_file()


def test_icon_is_the_only_file_the_prebuilt_provider_omits(layout):
    prebuilt = set(_without_licenses(_tree(layout.prebuilt, "usr")))
    source = set(_without_licenses(_tree(layout.source, "usr")))
    assert source - prebuilt == {f"usr/share/pixmaps/{RUNTIME}.png"}
    assert prebuilt - source == set()


def test_chromedriver_output_excludes_build_artifacts(layout):
    drivers = _tree(layout.prebuilt_driver, "usr")
    payload = _tree(layout.prebuilt, "usr")
    assert f"usr/lib/{RUNTIME}/chromedriver" in drivers
    assert f"usr/share/licenses/{RUNTIME}-bin-chromedriver/LICENSE" in drivers
    assert not any(p.endswith(".debug") for p in drivers)
    assert not any(p in payload for p in drivers), "split outputs share a file"


def test_prebuilt_recipe_declares_the_electron44_provision():
    fields = _srcinfo_fields(BIN_SRCINFO)
    # The published metadata has to carry the version the recipe actually builds at, or
    # the provides/conflicts entries below are a number nothing produces.
    assert fields.get("pkgver") == [BIN_PKGVER]
    assert f"{RUNTIME}={BIN_PKGVER}" in fields.get("provides", [])
    assert RUNTIME in fields.get("conflicts", [])
    assert f"{RUNTIME}-chromedriver={BIN_PKGVER}" in fields.get("provides", [])
    assert f"{RUNTIME}-chromedriver" in fields.get("conflicts", [])


def test_prebuilt_version_is_never_behind_the_source_recipe():
    # Flipping an app to -bin must not downgrade it.
    assert _numbers(BIN_PKGVER) >= _numbers(SOURCE_PKGVER)


def test_both_recipes_ship_the_same_launcher_source():
    assert filecmp.cmp(
        BIN_RECIPE.parent / "electron-launcher.sh",
        SOURCE_RECIPE.parent / "electron-launcher.sh",
        shallow=False,
    ), "the two providers must ship the same launcher"
