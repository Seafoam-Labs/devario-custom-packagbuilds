#!/usr/bin/env python3
"""Exercise docbook catalog migrations in a temporary root."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
XMLCATALOG = shutil.which("xmlcatalog")
XML_HOOK = ROOT / "devario-core/docbook-xml/docbook-xml.install"
XSL_HOOK = ROOT / "devario-core/docbook-xsl/docbook-xsl.install"


@unittest.skipUnless(BASH and XMLCATALOG, "bash and xmlcatalog are required")
class DocbookScriptlets(unittest.TestCase):
    def make_root(self, temporary):
        root = Path(temporary)
        (root / "etc/xml").mkdir(parents=True)
        (root / "bin").mkdir()
        (root / "bin/xmlcatalog").symlink_to(XMLCATALOG)
        return root

    def hook(self, root, path, function, *arguments):
        result = subprocess.run(
            [
                BASH,
                "-euc",
                'source "$1"; shift; "$@"',
                "hook",
                str(path),
                function,
                *arguments,
            ],
            cwd=root,
            env=dict(os.environ, PATH=str(root / "bin")),
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def entries(self, root):
        return list(ET.parse(root / "etc/xml/catalog").getroot())

    def test_docbook_xml_upgrade_keeps_one_delegate_per_uri(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_root(temporary)
            self.hook(root, XML_HOOK, "post_install", "4.5-11")
            self.assertEqual(len(self.entries(root)), 4)
            result = self.hook(
                root, XML_HOOK, "post_upgrade", "4.5-12", "4.5-11"
            )
            self.assertEqual(result.stderr, "")
            self.assertEqual(len(self.entries(root)), 4)
            self.assertEqual(
                {entry.attrib["catalog"] for entry in self.entries(root)},
                {"file:///etc/xml/docbook-xml"},
            )

    def test_docbook_xsl_upgrade_removes_old_stylesheet_rewrites(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self.make_root(temporary)
            self.hook(root, XSL_HOOK, "post_install", "1.79.2-9")
            self.assertEqual(len(self.entries(root)), 16)
            result = self.hook(
                root, XSL_HOOK, "post_upgrade", "1.79.3-1", "1.79.2-9"
            )
            self.assertEqual(result.stderr, "")
            self.assertEqual(len(self.entries(root)), 16)
            prefixes = [
                entry.attrib["rewritePrefix"] for entry in self.entries(root)
            ]
            self.assertFalse(
                any("xsl-stylesheets-1.79.2" in prefix for prefix in prefixes)
            )
            self.assertEqual(
                sum(
                    prefix.endswith("xsl-stylesheets-1.79.3")
                    for prefix in prefixes
                ),
                8,
            )
            self.assertEqual(
                sum(
                    prefix.endswith("xsl-stylesheets-1.79.3-nons")
                    for prefix in prefixes
                ),
                8,
            )


if __name__ == "__main__":
    unittest.main()
