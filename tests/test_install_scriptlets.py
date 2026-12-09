#!/usr/bin/env python3
"""Reject live vercmp calls in imported .install scriptlets and PKGBUILDs."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
# Match a vercmp token before the first # on the line. This treats # as a
# comment start, which is correct for the current generated scriptlets.
VERCMP_CALL = re.compile(r"[^#\n]*\bvercmp\b")

# Intentionally adapted files, if any. Keep this empty unless Devario starts
# shipping a vercmp compatibility binary.
ALLOWED = {}  # repository-relative path -> reason


class InstallScriptletTests(unittest.TestCase):
    def offenders(self, pattern):
        offenders = []
        for path in sorted(ROOT.rglob(pattern)):
            relative = path.relative_to(ROOT).as_posix()
            if relative in ALLOWED:
                continue
            for number, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1
            ):
                if VERCMP_CALL.match(line):
                    offenders.append(f"{relative}:{number}: {line.strip()}")
        return offenders

    def test_no_live_vercmp_calls(self):
        offenders = self.offenders("*.install")
        self.assertEqual(
            offenders, [], "live vercmp calls:\n" + "\n".join(offenders)
        )

    def test_no_live_vercmp_in_pkgbuilds(self):
        offenders = self.offenders("PKGBUILD")
        self.assertEqual(
            offenders, [], "live vercmp calls:\n" + "\n".join(offenders)
        )


if __name__ == "__main__":
    unittest.main()
