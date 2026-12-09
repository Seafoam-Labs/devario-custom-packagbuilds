# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise docbook catalog migrations in a temporary root."""

import os
import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
XMLCATALOG = shutil.which("xmlcatalog")
XML_HOOK = ROOT / "devario-core/docbook-xml/docbook-xml.install"
XSL_HOOK = ROOT / "devario-core/docbook-xsl/docbook-xsl.install"

pytestmark = pytest.mark.skipif(
    not (BASH and XMLCATALOG), reason="bash and xmlcatalog are required"
)


@pytest.fixture
def root(tmp_path):
    (tmp_path / "etc/xml").mkdir(parents=True)
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin/xmlcatalog").symlink_to(XMLCATALOG)
    return tmp_path


def hook(root, path, function, *arguments):
    assert BASH is not None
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
    assert result.returncode == 0, result.stderr
    return result


def entries(root):
    return list(ET.parse(root / "etc/xml/catalog").getroot())


def test_docbook_xml_upgrade_keeps_one_delegate_per_uri(root):
    hook(root, XML_HOOK, "post_install", "4.5-11")
    assert len(entries(root)) == 4
    result = hook(root, XML_HOOK, "post_upgrade", "4.5-12", "4.5-11")
    assert result.stderr == ""
    assert len(entries(root)) == 4
    assert {entry.attrib["catalog"] for entry in entries(root)} == {"file:///etc/xml/docbook-xml"}


def test_docbook_xsl_upgrade_removes_old_stylesheet_rewrites(root):
    hook(root, XSL_HOOK, "post_install", "1.79.2-9")
    assert len(entries(root)) == 16
    result = hook(root, XSL_HOOK, "post_upgrade", "1.79.3-1", "1.79.2-9")
    assert result.stderr == ""
    assert len(entries(root)) == 16
    prefixes = [entry.attrib["rewritePrefix"] for entry in entries(root)]
    assert not any("xsl-stylesheets-1.79.2" in prefix for prefix in prefixes)
    assert sum(prefix.endswith("xsl-stylesheets-1.79.3") for prefix in prefixes) == 8
    assert sum(prefix.endswith("xsl-stylesheets-1.79.3-nons") for prefix in prefixes) == 8
