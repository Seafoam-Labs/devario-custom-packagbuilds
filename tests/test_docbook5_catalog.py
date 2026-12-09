# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise target-root XML catalog registration without changing host catalogs."""

import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "devario-core/docbook5-xml/docbook5-xml.install"


def test_clean_install_reinstall_upgrade_and_removal_preserve_other_catalogs(tmp_path):
    catalog = tmp_path / "etc/xml/catalog"
    for phase in ("post_install", "post_install", "post_upgrade", "post_remove"):
        subprocess.run(
            ["bash", "-euc", 'source "$1"; "$2"', "catalog-hook", str(HOOK), phase],
            cwd=tmp_path,
            check=True,
        )
        entries = list(ET.parse(catalog).getroot())
        managed = [
            entry
            for entry in entries
            if entry.attrib.get("catalog", "").startswith("file:///etc/xml/docbook-")
        ]
        expected = 0 if phase == "post_remove" else 10
        assert len(managed) == expected
        assert len({tuple(sorted(entry.attrib.items())) for entry in managed}) == expected
        if phase == "post_install" and len(entries) == 10:
            subprocess.run(
                [
                    "xmlcatalog",
                    "--noout",
                    "--add",
                    "uri",
                    "urn:unrelated",
                    "file:///unrelated.xml",
                    str(catalog),
                ],
                check=True,
            )
        else:
            assert any(entry.attrib.get("name") == "urn:unrelated" for entry in entries)
