# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the Fluxer recipes' metadata and x86_64 payload staging."""

from __future__ import annotations

import stat
import subprocess
from pathlib import Path
from typing import NamedTuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECIPES = (
    pytest.param(ROOT / "devario-entertainment/fluxer", id="fluxer"),
    pytest.param(ROOT / "devario-entertainment/fluxer-canary", id="fluxer-canary"),
)


class Variant(NamedTuple):
    product: str
    desktopid: str
    channel: str


VARIANTS = {
    "fluxer": Variant("Fluxer", "app.fluxer.FluxerDesktop", "stable"),
    "fluxer-canary": Variant("Fluxer-Canary", "app.fluxer.FluxerDesktopCanary", "canary"),
}


def _bash(recipe: Path, code: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-ec", code, "fluxer-test", str(recipe / "PKGBUILD"), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _array(recipe: Path, name: str) -> list[str]:
    result = _bash(recipe, f'source "$1"; printf "%s\\n" "${{{name}[@]}}"')
    assert result.returncode == 0, result.stderr
    return result.stdout.splitlines()


def _scalar(recipe: Path, name: str) -> str:
    result = _bash(recipe, 'source "$1"; printf "%s" "${!2}"', name)
    assert result.returncode == 0, result.stderr
    return result.stdout


@pytest.mark.parametrize("recipe", RECIPES)
def test_metadata_is_x86_64_only_and_targets_upstream(recipe: Path) -> None:
    pkgname = recipe.name
    variant = VARIANTS[pkgname]
    pkgver = _scalar(recipe, "pkgver")

    assert _array(recipe, "arch") == ["x86_64"]
    assert _scalar(recipe, "url") == "https://fluxer.com"
    assert "glibc" in _array(recipe, "depends")
    assert f"{pkgname}-bin" in _array(recipe, "provides")
    assert f"{pkgname}-bin" in _array(recipe, "conflicts")
    assert f"{pkgname}-bin" in _array(recipe, "replaces")

    sources = _array(recipe, "source")
    assert len(sources) == 1
    assert f"desktop/{variant.channel}/linux/x64/{pkgver}/tar_gz" in sources[0]
    assert len(_array(recipe, "sha256sums")) == 1


def _stage_payload(
    recipe: Path,
    tmp_path: Path,
    icons: dict[str, bytes],
) -> tuple[subprocess.CompletedProcess[str], Path]:
    pkgver = _scalar(recipe, "pkgver")
    variant = VARIANTS[recipe.name]
    payload = tmp_path / "src" / f"{variant.product}-{pkgver}-linux-x64"
    payload.mkdir(parents=True)
    (payload / "chrome-sandbox").write_text("sandbox\n")
    (payload / recipe.name).write_text("electron\n")
    (payload / "LICENSE.electron.txt").write_text("MIT\n")
    (payload / "LICENSES.chromium.html").write_text("BSD\n")
    icon_dir = payload / "resources/icons"
    icon_dir.mkdir(parents=True)
    for name, data in icons.items():
        (icon_dir / name).write_bytes(data)
    pkgdir = tmp_path / "pkg"
    pkgdir.mkdir()
    result = _bash(
        recipe,
        'source "$1"; srcdir="$2"; pkgdir="$3"; CARCH=x86_64; package',
        str(tmp_path / "src"),
        str(pkgdir),
    )
    return result, pkgdir


@pytest.mark.parametrize("recipe", RECIPES)
def test_package_stages_x86_64_payload(recipe: Path, tmp_path: Path) -> None:
    pkgname = recipe.name
    variant = VARIANTS[pkgname]
    result, pkgdir = _stage_payload(
        recipe,
        tmp_path,
        {"16x16.png": b"16\n", "512x512.png": b"512\n", "icon.png": b"unsized\n"},
    )
    assert result.returncode == 0, result.stderr

    sandbox = pkgdir / "opt" / pkgname / "chrome-sandbox"
    assert stat.S_IMODE(sandbox.stat().st_mode) == 0o4755

    launcher = pkgdir / "usr/bin" / pkgname
    assert launcher.is_symlink()
    assert launcher.readlink() == Path(f"/opt/{pkgname}/{pkgname}")

    desktop = (pkgdir / f"usr/share/applications/{variant.desktopid}.desktop").read_text()
    assert f"Exec=/opt/{pkgname}/{pkgname} %U" in desktop
    assert "MimeType=x-scheme-handler/fluxer;" in desktop

    icon_dirs = sorted(p.name for p in (pkgdir / "usr/share/icons/hicolor").iterdir())
    assert icon_dirs == ["16x16", "512x512"]
    for icon_dir in icon_dirs:
        assert (pkgdir / f"usr/share/icons/hicolor/{icon_dir}/apps/{pkgname}.png").is_file()

    licenses = pkgdir / "usr/share/licenses" / pkgname
    for license_name in ("LICENSE.electron.txt", "LICENSES.chromium.html"):
        expected = Path(f"../../../../opt/{pkgname}/{license_name}")
        assert (licenses / license_name).readlink() == expected

    assert (pkgdir / "opt" / pkgname / "resources/icons/icon.png").is_file()


@pytest.mark.parametrize("recipe", RECIPES)
def test_package_rejects_missing_icons(recipe: Path, tmp_path: Path) -> None:
    result, _pkgdir = _stage_payload(recipe, tmp_path, {})
    assert result.returncode != 0
    assert "no sized icons found" in result.stderr
