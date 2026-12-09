# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard the container base recipe's set, configuration and first-run setup."""

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "devario-core/devario-container-base"
BASE_RECIPE = ROOT / "devario-core/devario-base"
BASE_CONFIG = BASE_RECIPE / "shelly.conf"
SRCINFO = RECIPE / ".SRCINFO"
ENTRYPOINT = "devario-container-entrypoint"
MARKER = "/var/lib/devario/shelly-keyring.ready"
FALLBACK = "set -- /usr/bin/bash"

# The metadata a data-only meta package may carry. A field appearing in the
# recipe that is not in this tuple means it grew build-time behaviour or a new
# identity claim, and both .SRCINFO and the documented package set have to be
# revisited with it. `provides`, `conflicts` and `replaces` are called out on
# their own below, because claiming `base` is the one addition that cannot be
# made even later: two packages providing it make every dependency statement
# that says `base` ambiguous (devario-os/docs/CONTAINERS.md).
ALLOWED_FIELDS = (
    "pkgname",
    "pkgver",
    "pkgrel",
    "pkgdesc",
    "url",
    "arch",
    "license",
    "depends",
    "backup",
    "source",
    "sha256sums",
)
PROBED_FIELDS = (
    *ALLOWED_FIELDS,
    "pkgbase",
    "epoch",
    "groups",
    "options",
    "provides",
    "conflicts",
    "replaces",
    "optdepends",
    "makedepends",
    "checkdepends",
    "install",
    "noextract",
    "pkggroups",
    "pkgusers",
    "md5sums",
    "sha512sums",
    "b2sums",
)

# The explicit direct set that the image build pins per version in its
# inventory. Keep it unpinned here; the repositories roll continuously.
DEPENDS = [
    "devario-filesystem",
    "devario-keyring",
    "shelly-cli",
    "bash",
    "coreutils",
    "grep",
    "sed",
    "tar",
    "gawk",
    "findutils",
    "diffutils",
    "file",
    "procps-ng",
    "psmisc",
    "which",
    "shadow",
    "bzip2",
    "gzip",
    "xz",
    "zstd",
    "licenses",
    "ca-certificates-mozilla",
    "ca-certificates-utils",
    "curl",
    "openssl",
    "libarchive",
    "gnupg",
    "git",
    "sudo",
    "sqlite",
    # CI conveniences: +12 packages, +15 MiB installed over the base closure.
    "jq",
    "ripgrep",
    "less",
    "rsync",
    "unzip",
    "zip",
    "time",
    "strace",
]
# `zip` is published in devario-development and `time` and `unzip` in
# devario-utilities, so the meta package lives in devario-core but needs three
# repositories. The shipped configuration has to enable them or it cannot be
# installed at all.
EXTRA_REPOSITORIES = ["devario-development", "devario-utilities"]
STATE_DIRECTORIES = [
    "etc/shelly.d/gnupg",
    "etc/shelly.d/hooks",
    "usr/share/rlpm/hooks",
    "var/cache/shelly/pkg",
    "var/lib/shelly",
]
SOCKET_UNITS = [
    "dirmngr",
    "gpg-agent",
    "gpg-agent-browser",
    "gpg-agent-extra",
    "gpg-agent-ssh",
    "keyboxd",
]

# Emit one <field>\t<value> line per declared metadata value. Field names are
# passed as arguments to keep the script free of interpolation.
METADATA_PROBE = """
source "$1"
shift
for field in "$@"; do
  declare -p "$field" >/dev/null 2>&1 || continue
  declare -n probed="$field"
  for item in "${probed[@]}"; do
    printf '%s\\t%s\\n' "$field" "$item"
  done
done
"""


def collect(lines):
    fields = {}
    for line in lines:
        key, separator, value = line.partition("\t")
        if separator:
            fields.setdefault(key, []).append(value)
    return fields


def pkgbuild_metadata():
    result = subprocess.run(
        ["bash", "-euc", METADATA_PROBE, "metadata", str(RECIPE / "PKGBUILD"), *PROBED_FIELDS],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return collect(result.stdout.splitlines())


def parse_config(path):
    """Return sections as ordered (key, value) lists; comments and blanks are ignored."""
    sections = {}
    current = None
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = line[1:-1]
            sections[current] = []
            continue
        assert current is not None, f"entry outside a section in {path}: {line}"
        key, separator, value = line.partition("=")
        sections[current].append((key.strip(), value.strip() if separator else None))
    return sections


def parse_srcinfo(path):
    fields = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.strip().partition(" = ")
        if separator and key != "pkgbase":
            fields.setdefault(key, []).append(value)
    return fields


def stage_package(tmp_path, recipe):
    """Run a recipe's package() with srcdir pointed at the recipe directory."""
    pkgdir = Path(tempfile.mkdtemp(dir=tmp_path)) / "pkg"
    result = subprocess.run(
        [
            "bash",
            "-euc",
            """
source "$1/PKGBUILD"
srcdir=$1
pkgdir=$2
package
""",
            "stage",
            str(recipe),
            str(pkgdir),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return pkgdir


def stage_entrypoint(tmp_path, marker_name="state/shelly-keyring.ready"):
    """Copy the entrypoint with its marker and its bash fallback relocated.

    Each relocation is asserted before it is applied. A rewrite that silently
    matches nothing would run the copy against the real filesystem instead of
    the sandbox, and as root that means creating the marker for real.
    """
    work = Path(tempfile.mkdtemp(dir=tmp_path))
    marker = work / marker_name
    script = work / "entrypoint"
    binary = work / "bin"
    binary.mkdir()
    bash = shutil.which("bash")
    assert bash is not None
    proof = work / "fallback-ran"
    fallback = binary / "fallback"
    fallback.write_text(f'#!{bash}\ntouch "{proof}"\n')
    fallback.chmod(0o755)
    text = (RECIPE / ENTRYPOINT).read_text()
    for original, replacement in ((MARKER, str(marker)), (FALLBACK, f"set -- {fallback}")):
        assert original in text, f"{ENTRYPOINT} no longer contains {original!r}"
        text = text.replace(original, replacement, 1)
    script.write_text(text)
    script.chmod(0o755)
    return work, script, marker, binary, proof


def test_metadata_is_a_single_data_only_meta_package():
    fields = pkgbuild_metadata()
    assert sorted(fields) == sorted(ALLOWED_FIELDS)
    assert fields["pkgname"] == ["devario-container-base"]
    assert re.search(r"^\d+$", fields["pkgver"][0])
    assert re.search(r"^\d+$", fields["pkgrel"][0])
    # Data-only and architecture independent; the published artifact is
    # devario-container-base-<version>-any.pkg.tar.zst.
    assert fields["arch"] == ["any"]
    assert fields["license"] == ["GPL-3.0-or-later"]
    assert fields["url"] == ["https://github.com/Seafoam-Labs/devario-os"]
    assert fields["depends"] == DEPENDS
    # glibc depends on the bare name `filesystem`. Shelly prefers a literal
    # package over a virtual provider unless a selected package already
    # satisfies the dependency, so the provider has to be requested first
    # or the transaction pulls the package devario-filesystem conflicts with.
    assert fields["depends"][0] == "devario-filesystem"
    # Exact pins belong to the image build's requested set and inventory; in
    # the recipe they would break the meta package on every bump. Minimums
    # are allowed, as devario-base uses for shadow and pam.
    assert [name for name in fields["depends"] if "=" in name] == []
    assert len(set(fields["depends"])) == len(fields["depends"])
    # The size of this set is Shelly's dependency graph, not the list:
    # `shelly` is the GUI meta that reaches gtk4, mesa and llvm-libs, and
    # `devario-base` adds the boot and desktop stack. Neither may return.
    for meta in ("shelly", "devario-base"):
        assert meta not in fields["depends"]
    # The nspawn bootstrap root builds packages, so bsdtar has to stay; and
    # bash is both the interpreter of the entrypoint and the image's CMD.
    assert "libarchive" in fields["depends"]
    assert "bash" in fields["depends"]
    assert fields["backup"] == ["etc/shelly.conf"]
    assert fields["source"] == ["shelly.conf", ENTRYPOINT]
    assert len(fields["sha256sums"]) == len(fields["source"])


def test_recipe_does_not_claim_the_base_identity():
    # Named apart from the field check above, because this is the invariant
    # the published metas depend on and the one a later edit is most likely
    # to reintroduce by copying devario-base.
    for field in ("provides", "conflicts", "replaces"):
        assert field not in pkgbuild_metadata()


def test_source_checksums_match_the_packaged_files():
    fields = pkgbuild_metadata()
    for name, expected in zip(fields["source"], fields["sha256sums"], strict=True):
        actual = hashlib.sha256((RECIPE / name).read_bytes()).hexdigest()
        assert actual == expected, name


def test_srcinfo_matches_the_recipe():
    metadata = pkgbuild_metadata()
    source = parse_srcinfo(SRCINFO)
    assert source["pkgname"] == ["devario-container-base"]
    # Equality in both directions: a field the recipe grows without the
    # adjacent .SRCINFO carrying it is as much a defect as one it drops.
    assert source == metadata
    for field in ("provides", "conflicts", "replaces"):
        assert field not in source


def test_srcinfo_is_the_one_the_generator_prints():
    """Formatting: tabs, field order, and the pkgbase/pkgname split."""
    if shutil.which("shelly") is None:
        pytest.skip("shelly is not installed")
    result = subprocess.run(
        ["shelly", "build", "--makesrcinfo", "PKGBUILD"],
        cwd=RECIPE,
        input="y\n",
        capture_output=True,
        text=True,
        timeout=180,
    )
    generated = result.stdout.partition("pkgbase = ")[2]
    if not generated:
        pytest.skip(f"no SRCINFO on stdout: {result.stderr[-400:]}")
    assert f"pkgbase = {generated}" == SRCINFO.read_text()


def test_container_config_is_the_base_config_with_only_its_overrides():
    base = parse_config(BASE_CONFIG)
    container = parse_config(RECIPE / "shelly.conf")
    assert set(container) == set(base)
    for name in base:
        if name != "options":
            assert container[name] == base[name], name
    base_options = Counter(base["options"])
    container_options = Counter(container["options"])
    assert base_options - container_options == Counter({("DownloadUser", "shelly-downloader"): 1})
    assert container_options - base_options == Counter({("DisableSandboxNetwork", None): 1})
    options = container["options"]
    assert ("HookDirMode", "Replace") in options
    assert [value for key, value in options if key == "HookDir"] == [
        "/usr/share/rlpm/hooks/",
        "/etc/shelly.d/hooks/",
    ]
    assert ("GPGDir", "/etc/shelly.d/gnupg/") in options
    assert ("ParallelDownloads", "5") in options
    assert "RootDir" not in [key for key, _ in options]
    assert "DownloadUser" not in [key for key, _ in options]
    for repository in EXTRA_REPOSITORIES:
        assert repository in container


def test_package_installs_state_and_first_run_entrypoint(tmp_path):
    pkgdir = stage_package(tmp_path, RECIPE)
    config = pkgdir / "etc/shelly.conf"
    entrypoint = pkgdir / "usr/bin" / ENTRYPOINT
    assert config.stat().st_mode & 0o777 == 0o644
    assert entrypoint.stat().st_mode & 0o777 == 0o755
    assert entrypoint.read_text() == (RECIPE / ENTRYPOINT).read_text()
    # The image stage sets ENTRYPOINT to this path, and the interpreter has
    # to exist in the assembled root before the first exec.
    assert entrypoint.read_text().splitlines()[0] == "#!/usr/bin/bash"
    for directory in STATE_DIRECTORIES:
        path = pkgdir / directory
        assert path.is_dir(), directory
        assert list(path.iterdir()) == [], directory
    wants = pkgdir / "usr/lib/systemd/system/sockets.target.wants"
    assert sorted(path.name for path in wants.iterdir()) == sorted(
        f"{unit}@etc-shelly.d-gnupg.socket" for unit in SOCKET_UNITS
    )
    for unit in SOCKET_UNITS:
        link = wants / f"{unit}@etc-shelly.d-gnupg.socket"
        assert str(link.readlink()) == f"../{unit}@.socket"


def test_shared_state_matches_devario_base(tmp_path):
    # package() duplicates devario-base's state directories and socket
    # activation links; keep the copies from drifting apart. The alpm
    # sysusers entry is not duplicated: RLPM resolves its download sandbox
    # user from DownloadUser, which this configuration leaves unset.
    container = stage_package(tmp_path, RECIPE)
    base = stage_package(tmp_path, BASE_RECIPE)
    for directory in STATE_DIRECTORIES:
        assert (base / directory).is_dir(), directory
        assert (container / directory).is_dir(), directory
    assert not (container / "usr/lib/sysusers.d/alpm.conf").exists()
    wants = "usr/lib/systemd/system/sockets.target.wants"
    assert sorted(path.name for path in (container / wants).iterdir()) == sorted(
        path.name for path in (base / wants).iterdir()
    )
    for path in (base / wants).iterdir():
        assert (container / wants / path.name).readlink() == path.readlink(), path.name


def test_entrypoint_initializes_the_keyring_once(tmp_path):
    work, script, marker, binary, _ = stage_entrypoint(tmp_path)
    calls = work / "calls"
    bash = shutil.which("bash")
    assert bash is not None
    shelly = binary / "shelly"
    shelly.write_text(f'#!{bash}\nprintf "%s\\n" "$*" >>"$SHELLY_CALLS"\n')
    shelly.chmod(0o755)
    env = dict(os.environ, PATH=f"{binary}:{os.environ['PATH']}", SHELLY_CALLS=str(calls))
    for expected in ("first", "second"):
        result = subprocess.run(
            [bash, str(script), "bash", "-c", f"printf {expected}"],
            env=env,
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout == expected
    assert marker.is_file()
    assert calls.read_text().splitlines() == ["keyring init -n", "keyring populate -n devario-core"]


def test_entrypoint_reports_a_failed_keyring_setup_and_still_execs(tmp_path):
    _work, script, marker, binary, _ = stage_entrypoint(tmp_path)
    bash = shutil.which("bash")
    assert bash is not None
    shelly = binary / "shelly"
    shelly.write_text(f"#!{bash}\nexit 1\n")
    shelly.chmod(0o755)
    env = dict(os.environ, PATH=f"{binary}:{os.environ['PATH']}")
    result = subprocess.run(
        [bash, str(script), "bash", "-c", "printf still-ran"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == "still-ran"
    assert not marker.exists()
    for line in (
        "shelly keyring init -n",
        "shelly keyring populate -n devario-core",
        f"install -Dm644 /dev/null {marker}",
    ):
        assert line in result.stderr
    assert "writable root filesystem" in result.stderr


def test_entrypoint_without_a_command_falls_back_to_bash(tmp_path):
    work, script, marker, _, proof = stage_entrypoint(tmp_path)
    bash = shutil.which("bash")
    assert bash is not None
    shelly = work / "bin" / "shelly"
    shelly.write_text(f"#!{bash}\nexit 0\n")
    shelly.chmod(0o755)
    env = dict(os.environ, PATH=f"{work / 'bin'}:{os.environ['PATH']}")
    result = subprocess.run([bash, str(script)], env=env, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert marker.is_file()
    # The image's CMD is /usr/bin/bash, so a run with no arguments has to
    # open a shell rather than exit; check what was exec'd, not just that
    # something exited cleanly.
    assert proof.is_file(), "the entrypoint did not exec its fallback command"
