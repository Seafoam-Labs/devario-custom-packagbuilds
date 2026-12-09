# SPDX-License-Identifier: GPL-3.0-or-later
"""Reject live vercmp calls in imported .install scriptlets and PKGBUILDs."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Match a vercmp token before the first # on the line. This treats # as a
# comment start, which is correct for the current generated scriptlets.
VERCMP_CALL = re.compile(r"[^#\n]*\bvercmp\b")

# Intentionally adapted files, if any. Keep this empty unless Devario starts
# shipping a vercmp compatibility binary.
ALLOWED = {}  # repository-relative path -> reason


def offenders(pattern):
    found = []
    for path in sorted(ROOT.rglob(pattern)):
        relative = path.relative_to(ROOT).as_posix()
        if relative in ALLOWED:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if VERCMP_CALL.match(line):
                found.append(f"{relative}:{number}: {line.strip()}")
    return found


def test_no_live_vercmp_calls():
    found = offenders("*.install")
    assert found == [], "live vercmp calls:\n" + "\n".join(found)


def test_no_live_vercmp_in_pkgbuilds():
    found = offenders("PKGBUILD")
    assert found == [], "live vercmp calls:\n" + "\n".join(found)
