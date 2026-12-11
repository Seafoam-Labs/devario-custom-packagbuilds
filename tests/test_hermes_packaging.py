# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard the hermes-agent split-output contract without building ~37k files.

One recipe base (`pkgbase=hermes-agent`) emits the agent runtime and the Electron
desktop app, so the desktop output's `hermes-agent>=pkgver` sibling dependency can
never be published against an older runtime than itself. The pairs below are what
keeps that promise and what keeps pm's tool store satisfied: the store set in
`system-tools.py` against the runtime output's `depends`, `_electron` against the
launcher's `exec` line and against the recipe that publishes that runtime, and the
install-stamp fields that make `hermes update` refuse. The desktop packaging
function runs against a fixture tree, and the launcher's own test (shipped from
the AUR recipe) runs against the launcher exactly as packaged — no downloads, no
chroot, no Electron.
"""

import ast
import os
import re
import shutil
import subprocess
import tempfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "devario-productivity/hermes-agent"
PKGBUILD = (RECIPE / "PKGBUILD").read_text()
LAUNCHER = (RECIPE / "hermes-desktop").read_text()
AGENT_ENV = (RECIPE / "hermes_agent_env.py").read_text()
SYSTEM_TOOLS = ast.parse((RECIPE / "system-tools.py").read_text())
ELECTRON_PROVIDER = ROOT / "devario-libs/electron44-bin/PKGBUILD"

# pm package in system-tools.py's TOOLS -> the package that provides the command.
STORE_PACKAGES = {
    "node": "nodejs",
    "npm": "npm",
    "ffmpeg": "ffmpeg",
    "ripgrep": "ripgrep",
    "python": "python",
    "uv": "uv",
}


def _scalar(text, name):
    """A top-level `name=value` scalar, ignoring its trailing comment."""
    match = re.search(rf"^{re.escape(name)}=(\S+)", text, re.MULTILINE)
    assert match, f"{name} is not declared at the top level"
    return match.group(1)


def _code():
    """The recipe without its comment lines."""
    return "\n".join(line for line in PKGBUILD.splitlines() if not line.lstrip().startswith("#"))


def _function(name):
    match = re.search(rf"^{re.escape(name)}\(\) \{{\n(.*?)^\}}", PKGBUILD, re.MULTILINE | re.DOTALL)
    assert match, f"{RECIPE / 'PKGBUILD'} defines no {name}()"
    return match.group(1)


def _array(name, where=PKGBUILD):
    """Elements of the first `name=(...)` array in `where`."""
    start = where.index(f"{name}=(") + len(f"{name}=(")
    depth, end = 1, start
    while depth:
        if where[end] == "(":
            depth += 1
        elif where[end] == ")":
            depth -= 1
        end += 1
    return [
        token.strip("'\"") for token in where[start : end - 1].split() if not token.startswith("#")
    ]


def _literal(tree, name):
    """A module-level literal assignment of a parsed module."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            return ast.literal_eval(node.value)
    pytest.fail(f"system-tools.py assigns no {name}")


def _run_package(srcdir, pkgdir, function="package_hermes-agent-desktop"):
    return subprocess.run(
        [
            "bash",
            "-e",
            "-c",
            'source "$1"; srcdir="$2"; pkgdir="$3"; pkgname=hermes-agent-desktop; '
            'cd "$srcdir"; ' + function,
            "fixture",
            str(RECIPE / "PKGBUILD"),
            str(srcdir),
            str(pkgdir),
        ],
        capture_output=True,
        text=True,
    )


def _extracted_dir(source):
    """The archive directory name the recipe's _extract_dir() echoes."""
    tag = _scalar(PKGBUILD, "_pkgver_tag")
    return source / f"hermes-agent-{tag.lstrip('v')}"


def _fixture(source):
    """The extract directory package_hermes-agent-desktop() expects, minus the build."""
    shutil.copy2(RECIPE / "hermes-desktop", source / "hermes-desktop")
    tree = _extracted_dir(source)
    resources = tree / "apps/desktop/release/linux-unpacked/resources"
    (resources / "app.asar.unpacked/dist/assets").mkdir(parents=True)
    (resources / "app.asar").write_text("asar")
    (resources / "app.asar.unpacked/dist/assets/main-abc123.css").write_text(".flex{display:flex}")
    (resources / "install-stamp.json").write_text('{"builtAt":"2026-11-14T00:00:00.000Z"}\n')
    (tree / "apps/desktop/assets").mkdir(parents=True)
    (tree / "apps/desktop/assets/icon.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (tree / "LICENSE").write_text("MIT\n")


def test_one_base_emits_both_outputs_in_order():
    assert _scalar(PKGBUILD, "pkgbase") == "hermes-agent"
    assert _array("pkgname") == ["hermes-agent", "hermes-agent-desktop"]
    for function in ("package_hermes-agent", "package_hermes-agent-desktop"):
        _function(function)


def test_desktop_pins_the_sibling_output_not_a_bin_twin():
    depends = _array("depends", _function("package_hermes-agent-desktop"))
    assert "hermes-agent>=${pkgver}" in depends
    assert "${_electron}" in depends
    assert "conflicts=" not in _code()
    assert "provides=" not in _code()
    for entry in depends + _array("optdepends", _function("package_hermes-agent-desktop")):
        assert "-bin" not in entry


def test_x86_64_only_while_the_pnpm_pin_is():
    assert _array("arch") == ["x86_64"]
    assert "@pnpm/exe.linux-x64" in PKGBUILD


def test_launcher_names_the_system_runtime_and_the_agent_cli():
    electron = _scalar(PKGBUILD, "_electron")
    libdir = _scalar(PKGBUILD, "_libname")
    assert f"exec /usr/bin/{electron} " in LAUNCHER
    assert "export HERMES_DESKTOP_HERMES=/usr/bin/hermes" in LAUNCHER
    assert f"export HERMES_DESKTOP_RESOURCES_PATH=/usr/lib/{libdir}" in LAUNCHER
    assert "export HERMES_DESKTOP_PACKAGE_MANAGED_RUNTIME=1" in LAUNCHER
    # The agent runtime is this recipe's own output; no AUR helper, no -bin twin.
    assert "AUR" not in LAUNCHER
    assert "-bin" not in LAUNCHER


def test_named_runtime_is_published_by_this_tree():
    provider = ELECTRON_PROVIDER.read_text()
    assert _scalar(PKGBUILD, "_electron") == "electron" + _scalar(provider, "_major")
    assert "_runtime=electron${_major}" in provider
    assert 'provides=("${_runtime}=${pkgver}")' in provider


def test_the_runtime_that_gets_staged_is_installed_while_building():
    # prepare() copies /usr/lib/electronNN over the locked electron package's
    # dist/ and check() loads node-pty under that binary, so the build root has
    # to hold the runtime. The desktop output's depends=() does not do it: the
    # resolver hands bootstrap/build/check requirements to the root and treats
    # split depends as installer metadata (electron44 resolves through
    # devario-libs/electron44-bin's provides).
    assert "${_electron}" in _array("makedepends")
    assert '! -s "/usr/lib/${_electron}/version"' in _function("prepare")


def test_an_older_system_runtime_is_refused():
    prepare = _function("prepare")
    assert "${locked_electron%%.*} > ${system_electron%%.*}" in prepare
    assert '"/usr/lib/${_electron}/version"' in prepare
    # Upstream's packager admits only a dist/version naming its own lock.
    assert '"${electron_dir}/dist/version"' in prepare


def test_every_stored_tool_is_a_dependency():
    assert sorted(_literal(SYSTEM_TOOLS, "TOOLS")) == sorted(STORE_PACKAGES)
    assert _literal(SYSTEM_TOOLS, "ON_PATH") == ("node", "npm")
    depends = _array("depends", _function("package_hermes-agent"))
    for package in STORE_PACKAGES.values():
        assert any(re.split(r"[<>=]", entry)[0] == package for entry in depends), (
            f"system-tools.py stores {package}, depends=() does not require it"
        )


def test_python_minor_is_pinned_by_both_the_venv_and_depends():
    # The venv only runs on the minor it was built for, so depends=() must
    # ask for that minor and no newer — and the interval must not be empty.
    low = tuple(map(int, _scalar(PKGBUILD, "_pyver").split(".")))
    high = tuple(map(int, _scalar(PKGBUILD, "_pymax").split(".")))
    assert low < high
    package = _function("package_hermes-agent")
    assert "python>=${_pyver}" in package
    assert "python<${_pymax}" in package
    assert '--python "/usr/bin/python${_pyver}"' in _function("build")
    assert "UV_PYTHON_DOWNLOADS=never" in _function("build")


def test_stamp_names_pacman_as_steward_and_the_store_as_runtime_dir():
    package = _function("package_hermes-agent")
    assert _scalar(PKGBUILD, "_optname") == "hermes-agent"
    assert "--update-mechanism external" in package
    assert 'stamp["distribution"] = "pacman"' in package
    assert 'stamp["runtimeDir"] = store' in package
    assert '"/opt/${_optname}/system-store/tools"' in package
    assert 'venv/bin/python -B "$srcdir/system-tools.py"' in package


def test_lazy_installs_leave_opt_and_the_agent_tree_sealed():
    package = _function("package_hermes-agent")
    assert "HERMES_DISABLE_LAZY_INSTALLS=1" in package
    assert 'HERMES_LAZY_INSTALL_TARGET="$XDG_DATA_HOME/hermes-agent/python"' in package
    assert 'os.environ.get("XDG_DATA_HOME")' in AGENT_ENV
    assert '"/opt/hermes-agent/apps/desktop/dist-webapp"' in AGENT_ENV
    assert "export HERMES_WEBAPP_DIST=/opt/${_optname}/apps/desktop/dist-webapp" in package
    assert _scalar(PKGBUILD, "_optname") == "hermes-agent"
    # No package hook, no shipped unit: config seeding stays in first-run.
    assert not re.search(r"^install=", PKGBUILD, re.MULTILINE)
    assert ".service" not in PKGBUILD


def test_version_drift_stops_the_build():
    assert "move _pnpmver and sha256sums_x86_64" in _function("prepare")
    assert "raise _uvmin" in _function("check")
    assert len(re.findall(r"^  patch --batch --fuzz=0", PKGBUILD, re.MULTILINE)) == 6


def test_the_icon_lands_in_a_directory_of_its_own_size():
    # assets/icon.png is 1024x1024; the AUR recipe installs it under a
    # hicolor size directory that disagrees with the bitmap.
    assert "hicolor/1024x1024/apps/${_upstream,,}.png" in PKGBUILD


def test_builder_resources_are_allowlisted_and_the_renderer_is_styled():
    package = _function("package_hermes-agent-desktop")
    assert "unexpected electron-builder resource" in package
    for resource in (
        "app.asar",
        "app.asar.unpacked",
        "install-stamp.json",
        "icon.ico",
        "app-update.yml",
        "default_app.asar",
    ):
        assert resource in package
    assert r"'\.flex{'" in _function("check")


def test_strip_stays_out_of_makepkg_hands():
    assert "!strip" in _array("options")
    assert "strip --strip-unneeded" in _function("package_hermes-agent")
    assert "compileall" in _function("package_hermes-agent")
    package = _function("package_hermes-agent")
    assert 'rm -f "$_optdir/venv/.lock"' in package
    assert "chmod -R a+rX" in package


@pytest.fixture
def desktop(tmp_path):
    srcdir = tmp_path
    _fixture(srcdir)
    dest = srcdir / "pkg"
    dest.mkdir()
    return types.SimpleNamespace(srcdir=srcdir, dest=dest)


def test_ships_resources_launcher_and_desktop_entry(desktop):
    result = _run_package(desktop.srcdir, desktop.dest)
    assert result.returncode == 0, result.stdout + result.stderr
    lib = desktop.dest / "usr/lib/hermes-agent-desktop"
    for path in (
        lib / "app.asar",
        lib / "app.asar.unpacked/dist/assets/main-abc123.css",
        lib / "install-stamp.json",
        desktop.dest / "usr/bin/hermes-desktop",
        desktop.dest / "usr/share/applications/hermes-desktop.desktop",
        desktop.dest / "usr/share/icons/hicolor/1024x1024/apps/hermes.png",
        desktop.dest / "usr/share/licenses/hermes-agent-desktop/LICENSE",
    ):
        assert path.is_file(), f"{path.relative_to(desktop.dest)} is missing"
    assert os.access(desktop.dest / "usr/bin/hermes-desktop", os.X_OK)
    entry = (desktop.dest / "usr/share/applications/hermes-desktop.desktop").read_text()
    assert "Exec=/usr/bin/hermes-desktop %U" in entry
    assert "MimeType=x-scheme-handler/hermes;" in entry
    assert "StartupWMClass=Hermes" in entry
    # The Icon= key must name the bitmap the recipe actually installs.
    icon_match = re.search(r"^Icon=(\S+)$", entry, re.MULTILINE)
    assert icon_match is not None
    icon = icon_match.group(1)
    assert (desktop.dest / f"usr/share/icons/hicolor/1024x1024/apps/{icon}.png").is_file()
    # Electron itself is never carried: the launcher runs /usr/bin/electronNN.
    assert not (lib / "electron").exists()


def test_an_unexpected_builder_resource_stops_the_packaging(desktop):
    (
        _extracted_dir(desktop.srcdir) / "apps/desktop/release/linux-unpacked"
        "/resources/chrome_100_percent.pak"
    ).write_text("new resource")
    result = _run_package(desktop.srcdir, desktop.dest)
    assert result.returncode != 0
    assert "unexpected electron-builder resource" in result.stdout + result.stderr


def test_a_missing_asar_stops_the_packaging(desktop):
    (
        _extracted_dir(desktop.srcdir) / "apps/desktop/release/linux-unpacked/resources/app.asar"
    ).unlink()
    result = _run_package(desktop.srcdir, desktop.dest)
    assert result.returncode != 0
    assert "missing required app resources" in result.stdout + result.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="the launcher's own tests need node")
def test_the_launcher_behaves_as_packaged():
    node = shutil.which("node")
    assert node is not None  # the skipif marker above guarantees node
    result = subprocess.run(
        ["node", str(RECIPE / "launcher.test.cjs")],
        capture_output=True,
        text=True,
        env={
            "PATH": os.pathsep.join([str(Path(node).parent), "/usr/bin", "/bin"]),
            "HOME": tempfile.gettempdir(),
            "TMPDIR": tempfile.gettempdir(),
            "HERMES_LAUNCHER_PATH": str(RECIPE / "hermes-desktop"),
        },
    )
    assert result.returncode == 0, result.stdout + result.stderr
    # node:test in either reporter format: four launcher cases, none failing.
    assert re.search(r"(?:#|\u2139) pass 4", result.stdout)
    assert not re.search(r"(?:#|\u2139) fail [1-9]", result.stdout)


# `.SRCINFO` is what the resolver and the builder read, not the shell variables.


def sections():
    text = (RECIPE / ".SRCINFO").read_text()
    parts = re.split(r"^pkgname = ", text, flags=re.MULTILINE)
    assert [p.splitlines()[0] for p in parts[1:]] == ["hermes-agent", "hermes-agent-desktop"]
    return parts[1:]


def test_version_dependency_intervals_are_not_empty():
    def number(value):
        return tuple(int(part) for part in re.findall(r"\d+", value.split("-", 1)[0]))

    for section in sections():
        above, below = {}, {}
        for dep in re.findall(r"^\tdepends = (\S+)$", section, re.MULTILINE):
            match = re.fullmatch(r"([A-Za-z0-9@._+-]+?)([<>]=?)(.+)", dep)
            if not match:
                continue
            name, operator, version = match.groups()
            (above if operator in (">", ">=") else below).setdefault(name, []).append(
                number(version)
            )
        for name, floors in above.items():
            for ceiling in below.get(name, ()):
                assert any(floor < ceiling for floor in floors), (
                    f".SRCINFO asks for {name}>={floors} and {name}<{ceiling}"
                )


def test_the_electron_runtime_reaches_the_isolated_build_root():
    base = (RECIPE / ".SRCINFO").read_text().split("pkgname = ", 1)[0]
    assert "\tmakedepends = electron44" in base


def test_sibling_provisions_survive_the_split():
    agent, desktop = sections()
    assert f"\tdepends = hermes-agent>={_scalar(PKGBUILD, 'pkgver')}" in desktop
    assert "\tdepends = electron44" in desktop
    assert "\tdepends = python>=3.14" in agent
    assert "\tdepends = python<3.15" in agent
    assert "\tconflicts = " not in agent + desktop
    assert "\tprovides = " not in agent + desktop
