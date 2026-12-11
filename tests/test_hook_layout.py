# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify native hook paths and stage hook packaging without compiling applications."""

import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_recipe(recipe, source, package, function="package", prelude=""):
    result = subprocess.run(
        [
            "bash",
            "-e",
            "-c",
            'source "$1"; srcdir="$2"; pkgdir="$3"; cd "$srcdir"; ' + prelude + "; " + function,
            "fixture",
            str(recipe / "PKGBUILD"),
            str(source),
            str(package),
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)


def test_all_recipe_destinations_are_native():
    paths = sorted(ROOT.glob("devario-*/*/PKGBUILD")) + sorted(
        ROOT.glob("isolation-builder/*/PKGBUILD")
    )
    assert paths
    for path in paths:
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if line.lstrip().startswith("#"):
                continue
            # This substitution removes the upstream Makefile's default.
            if "sed -i 's|/libalpm/hooks|/rlpm/hooks|g' Makefile" in line:
                continue
            assert not re.search(r"(?:libalpm/(?:hooks|scripts)|pacman\.d/hooks)", line), (
                f"{path}:{number}"
            )


def test_bundled_hooks_use_native_commands_and_targets():
    count = 0
    paths = list(ROOT.glob("devario-*/*/*")) + list(ROOT.glob("isolation-builder/*/*"))
    for path in paths:
        if not path.is_file() or not (
            path.suffix == ".hook" or path.name in ("hook.install", "hook.remove", "hook.upgrade")
        ):
            continue
        text = path.read_text()
        count += 1
        assert "[Trigger]" in text, str(path)
        assert "[Action]" in text, str(path)
        assert re.search(r"(?m)^When\s*=\s*(PreTransaction|PostTransaction)\s*$", text), str(path)
        assert re.search(r"(?m)^Exec\s*=\s*/", text), str(path)
        assert not re.search(r"libalpm/|pacman\.d/|var/lib/texmf/arch/", text), str(path)
        assert not re.search(r"(?m)^Exec\s*=.*\b(?:pacman|pactree|pacconf|expac)\b", text), str(
            path
        )
    assert count > 50


def test_native_configuration_preserves_override_order():
    text = (ROOT / "devario-installer/devario-base/shelly.conf").read_text()
    lines = [line.strip() for line in text.splitlines() if not line.lstrip().startswith("#")]
    assert "HookDirMode = Replace" in lines
    hooks = [
        line.split("=", 1)[1].strip().rstrip("/")
        for line in lines
        if re.match(r"HookDir\s*=", line)
    ]
    assert hooks == ["/usr/share/rlpm/hooks", "/etc/shelly.d/hooks"]


def test_recipes_reading_texlive_fragments_match_the_helper_write_path():
    writer = (ROOT / "devario-utilities/texlive-texmf/PKGBUILD").read_text()
    written = set(
        re.findall(r'install -Dm644 \$1\.(?:fmts|maps) -t "\$pkgdir"(/\S+)$', writer, re.MULTILINE)
    )
    assert written == {"/var/lib/texmf/devario/installedpkgs"}
    for recipe in sorted(ROOT.glob("devario-*/*/PKGBUILD")) + sorted(
        ROOT.glob("isolation-builder/*/PKGBUILD")
    ):
        for directory in re.findall(
            r'(/var/lib/texmf[^"\s]*)/\*\.(?:fmts|maps)', recipe.read_text()
        ):
            assert directory in written, str(recipe)


def test_neovim_hook_and_helper_install_together(tmp_path):
    recipe = ROOT / "devario-development/neovim"
    source = tmp_path / "src"
    package = tmp_path / "pkg"
    source.mkdir()
    for name in ("nvimdoc", "nvimdoc.hook"):
        shutil.copy2(recipe / name, source / name)
    # Touch every file the recipe's package() installs, so upstream file
    # renames (e.g. the 0.13 org.neovim.nvim.desktop) keep passing.
    installed = re.findall(r"install -Dm644 (\S+) -t", (recipe / "PKGBUILD").read_text())
    assert installed
    for name in installed:
        path = source / "neovim" / name.strip("\"'")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    run_recipe(
        recipe, source, package, prelude='cmake() { mkdir -p "$pkgdir/usr/share/nvim/runtime"; }'
    )
    hook = package / "usr/share/rlpm/hooks/nvimdoc.hook"
    exec_match = re.search(r"(?m)^Exec = (.+)$", hook.read_text())
    assert exec_match is not None
    command = exec_match.group(1)
    assert os.access(package / command.lstrip("/"), os.X_OK)
    assert not (package / "usr/share/libalpm").exists()


def test_texinfo_hook_installation(tmp_path):
    recipe = ROOT / "isolation-builder/texinfo"
    source = tmp_path / "src"
    package = tmp_path / "pkg"
    source.mkdir()
    for name in ("texinfo-install.hook", "texinfo-remove.hook"):
        shutil.copy2(recipe / name, source / name)
    run_recipe(recipe, source, package, prelude="make() { :; }")
    assert len(list((package / "usr/share/rlpm/hooks").glob("*.hook"))) == 2
    assert not (package / "usr/share/libalpm").exists()


def test_texlive_metadata_hooks_and_helpers_agree(tmp_path):
    recipe = ROOT / "devario-utilities/texlive-texmf"
    source = tmp_path / "src"
    package = tmp_path / "pkg"
    source.mkdir()
    for path in recipe.iterdir():
        if path.is_file():
            shutil.copy2(path, source / path.name)
    for name in ("pkgdesc-basic", "depends-basic", "packages-basic"):
        (source / name).write_text("")
    for suffix in ("fmts", "maps", "dat", "dat.lua", "def"):
        (source / ("basic." + suffix)).write_text("fixture-marker\n")
    files = (
        "web2c/updmap.cfg",
        "web2c/fmtutil.cnf",
        "web2c/fmtutil-hdr.cnf",
        "web2c/mktex.cnf",
        "web2c/texmf.cnf",
        "web2c/updmap-hdr.cfg",
        "dvipdfmx/dvipdfmx.cfg",
        "dvips/config/config.ps",
        "xdvi/XDvi",
        "tex/generic/tex-ini-files/pdftexconfig.tex",
        "tex/generic/config/language.dat",
        "tex/generic/config/language.dat.lua",
        "tex/generic/config/language.def",
        "tex/generic/config/language.us",
        "tex/generic/config/language.us.lua",
        "tex/generic/config/language.us.def",
    )
    for name in files:
        path = source / "texlive-basic/texmf-dist" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("header\n")
    for name in ("TeXLive/test.pm", "texlive.tlpdb", "installer/config.guess"):
        path = source / "tlpkg" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    run_recipe(recipe, source, package, function="package_texlive-basic", prelude=":")
    metadata = package / "var/lib/texmf/devario/installedpkgs"
    assert len(list(metadata.iterdir())) == 5
    assert not (package / "var/lib/texmf/arch").exists()
    for path in (package / "usr/share/rlpm/hooks").glob("*.hook"):
        exec_match = re.search(r"(?m)^Exec = (\S+)", path.read_text())
        assert exec_match is not None, path
        command = exec_match.group(1)
        if command.startswith("/usr/share/rlpm/scripts/"):
            assert os.access(package / command.lstrip("/"), os.X_OK)
    # This helper uses only relative fixture files, so execute it directly.
    subprocess.run(
        ["bash", str(package / "usr/share/rlpm/scripts/texlive-language")], cwd=package, check=True
    )
    for suffix in ("dat", "dat.lua", "def"):
        output = package / ("etc/texmf/tex/generic/config/language." + suffix)
        assert "fixture-marker" in output.read_text()
