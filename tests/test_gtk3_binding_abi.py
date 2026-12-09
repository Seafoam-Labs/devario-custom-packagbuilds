# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise both binding generations' package ABI guards with real ELF fixtures."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


# vercmp stays one function so it can be read side by side with pacman's algorithm.
def vercmp(left, right):  # noqa: C901
    """Compare two full versions with pacman's algorithm, without needing vercmp(8)."""

    def split(full):
        epoch, colon, rest = full.partition(":")
        if not colon:
            epoch, rest = "0", full
        version, dash, release = rest.rpartition("-")
        if not dash:
            version, release = rest, "0"
        return int(epoch or 0), version, release

    def segments(value):
        # rpmvercmp: digit runs compare numerically, letter runs lexically; separators drop out.
        tokens, index = [], 0
        while index < len(value):
            character = value[index]
            if character.isdigit():
                start = index
                while index < len(value) and value[index].isdigit():
                    index += 1
                tokens.append(("num", value[start:index].lstrip("0") or "0"))
            elif character.isascii() and character.isalpha():
                start = index
                while index < len(value) and value[index].isascii() and value[index].isalpha():
                    index += 1
                tokens.append(("alpha", value[start:index]))
            else:
                index += 1
        return tokens

    def compare(left_version, right_version):
        left_segments = segments(left_version)
        right_segments = segments(right_version)
        # Segment counts may differ; the length comparison below decides that case.
        for (kind, one), (other_kind, other) in zip(left_segments, right_segments, strict=False):
            if kind != other_kind:
                # A digit run is newer than a letter run, per rpmvercmp.
                return 1 if kind == "num" else -1
            if one == other:
                continue
            if kind == "num":
                if len(one) != len(other):
                    return 1 if len(one) > len(other) else -1
                return 1 if one > other else -1
            return 1 if one > other else -1
        if len(left_segments) == len(right_segments):
            return 0
        return 1 if len(left_segments) > len(right_segments) else -1

    left_epoch, left_version, left_release = split(left)
    right_epoch, right_version, right_release = split(right)
    if left_epoch != right_epoch:
        return 1 if left_epoch > right_epoch else -1
    return compare(left_version, right_version) or compare(left_release, right_release)


CASES = (
    ("atkmm", (("libatkmm-1.6.so", 1),), "2.36.4-1"),
    ("cairomm", (("libcairomm-1.0.so", 1),), "1.19.1-1"),
    ("atkmm-2.36", (("libatkmm-2.36.so", 1),), None),
    ("cairomm-1.16", (("libcairomm-1.16.so", 1),), None),
    ("glibmm-2.68", (("libglibmm-2.68.so", 1), ("libgiomm-2.68.so", 1)), None),
    ("libsigc++-3.0", (("libsigc-3.0.so", 0),), None),
)

ABI_VARIANTS = [
    (name, variant, faulty_library)
    for name, libraries, _ in CASES
    for variant, faulty_library in [("correct", None)]
    + [(variant, library) for library, _ in libraries for variant in ("wrong", "missing")]
]


@pytest.mark.parametrize(("name", "variant", "faulty_library"), ABI_VARIANTS)
def test_packages_accept_required_abi_and_reject_wrong_or_missing_library(
    tmp_path, name, variant, faulty_library
):
    libraries = next(libraries for case, libraries, _ in CASES if case == name)
    root = tmp_path
    fixtures = root / "fixtures"
    fixtures.mkdir()
    for library, major in libraries:
        if variant == "missing" and library == faulty_library:
            continue
        soname = library + (".999" if library == faulty_library else f".{major}")
        subprocess.run(
            [
                "cc",
                "-shared",
                "-fPIC",
                "-x",
                "c",
                "-",
                "-o",
                str(fixtures / library),
                "-Wl,-soname," + soname,
            ],
            input="int fixture(void) { return 0; }\n",
            text=True,
            check=True,
        )
    # Mock only Meson's installation. Run the real package function,
    # including readelf verification and documentation splitting.
    result = subprocess.run(
        [
            "bash",
            "-c",
            """
set -e
source "$1"
pkgdir="$PWD/pkg"
fixtures="$2"
meson() {
  mkdir -p "$pkgdir/usr/lib" "$pkgdir/usr/share/doc" "$pkgdir/usr/share/devhelp"
  cp -a "$fixtures/." "$pkgdir/usr/lib/"
}
"package_$3"
""",
            "test",
            str(ROOT / "devario-core" / name / "PKGBUILD"),
            str(fixtures),
            name,
        ],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if variant == "correct":
        assert result.returncode == 0, result.stderr
    else:
        assert result.returncode != 0


@pytest.mark.parametrize(
    ("name", "old_version"),
    [(name, old_version) for name, _, old_version in CASES if old_version is not None],
)
def test_corrected_packages_upgrade_published_incompatible_versions(name, old_version):
    version = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; printf "%s:%s-%s" "$epoch" "$pkgver" "$pkgrel"',
            "test",
            str(ROOT / "devario-core" / name / "PKGBUILD"),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    comparison = vercmp(version, old_version)
    assert comparison > 0


def test_new_generations_have_distinct_package_names_and_abi_provisions():
    # The uniqueness checks accumulate across packages, so this stays one loop.
    legacy = {"atkmm", "cairomm", "glibmm", "libsigc++"}
    all_names = set()
    all_libraries = set()
    for name, libraries, _ in CASES:
        metadata = (ROOT / "devario-core" / name / ".SRCINFO").read_text()
        fields = {}
        for line in metadata.splitlines():
            if " = " in line:
                key, value = line.strip().split(" = ", 1)
                fields.setdefault(key, []).append(value)
        names = set(fields["pkgname"])
        assert names == {name, name + "-docs"}
        assert not names & all_names
        all_names.update(names)
        provides = set(fields["provides"])
        expected = {
            item for library, major in libraries for item in (library, f"{library}={major}-64")
        }
        assert provides == expected
        assert not provides & all_libraries
        all_libraries.update(provides)
        for key in ("provides", "conflicts", "replaces"):
            assert not ({value.split("=")[0] for value in fields.get(key, [])} & legacy)
