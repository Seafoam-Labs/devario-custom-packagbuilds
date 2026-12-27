# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline tests for scripts/inspect_dependencies.py."""

from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "inspect_dependencies.py"


def load_module() -> Any:
    """Import the standalone script by path; scripts/ is not a package."""
    spec = importlib.util.spec_from_file_location("inspect_dependencies", SCRIPT)
    if spec is None or spec.loader is None:
        msg = f"cannot load {SCRIPT}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = load_module()


def make_record(
    name: str,
    version: str = "1.0-1",
    *,
    arch: str = "x86_64",
    source: str | None = None,
    provides: Sequence[str] = (),
) -> Any:
    """Make a normalized record for resolver tests."""
    return tool.PackageRecord(
        uid=source or f"test:{name}:{arch}",
        name=name,
        version=version,
        architecture=arch,
        source=source or f"test:{name}",
        metadata_format="pkginfo",
        provides=[tool.parse_relation(item) for item in provides],
    )


def resolve(records: Sequence[Any], relation: str, *, requiring_arch: str = "x86_64") -> Any:
    """Resolve one relation against an isolated catalog."""
    requiring = make_record("root", arch=requiring_arch, source="test:root")
    catalog = tool.Catalog()
    catalog.add(requiring)
    for record in records:
        catalog.add(record)
    return tool.resolve_from_catalog(catalog, requiring, tool.parse_relation(relation), "runtime")


def write_archive(
    path: Path,
    members: Sequence[tuple[str, bytes]],
    *,
    symlinks: dict[str, str] | None = None,
) -> Path:
    """Write a small package-like tar archive without touching the checkout."""
    mode = "w:zst" if path.name.endswith(".zst") else "w"
    with tarfile.open(path, mode) as archive:
        for name, data in members:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
        for name, target in (symlinks or {}).items():
            info = tarfile.TarInfo(name)
            info.type = tarfile.SYMTYPE
            info.linkname = target
            archive.addfile(info)
    return path


def test_pkginfo_fields_and_repeated_relations() -> None:
    diagnostics: list[Any] = []
    block = tool.parse_pkginfo(
        "# comment\n"
        "pkgname = demo\n"
        "pkgver = 1.2.3-1\n"
        "arch = x86_64\n"
        "depend = foo>=1.0: runtime foo\n"
        "depend = bar\n"
        "makedepend = meson\n"
        "checkdepend = pytest\n"
        "optdepend = curl: optional curl\n"
        "provides = libdemo.so=4-64\n",
        "fixture",
        diagnostics,
    )
    records = tool.records_from_block(
        block, source="fixture", source_index=0, diagnostics=diagnostics
    )
    assert len(records) == 1
    record = records[0]
    assert record.version == "1.2.3-1"
    assert [item.raw for item in record.dependencies["runtime"]] == ["foo>=1.0: runtime foo", "bar"]
    assert record.dependencies["runtime"][0].description == "runtime foo"
    assert [item.raw for item in record.dependencies["make"]] == ["meson"]
    assert [item.raw for item in record.dependencies["check"]] == ["pytest"]
    assert [item.raw for item in record.dependencies["optional"]] == ["curl: optional curl"]
    assert [item.raw for item in record.provides] == ["libdemo.so=4-64"]
    assert not diagnostics


def test_srcinfo_split_blocks_inherit_and_override(tmp_path: Path) -> None:
    path = tmp_path / ".SRCINFO"
    path.write_text(
        "pkgbase = demo\n"
        "\tpkgver = 1.2.3\n"
        "\tpkgrel = 2\n"
        "\tepoch = 1\n"
        "\tarch = x86_64\n"
        "\tarch = aarch64\n"
        "\tmakedepends = base-tool\n"
        "\n"
        "pkgname = demo\n"
        "\tdepends = libfoo>=1.0: runtime foo\n"
        "\n"
        "pkgname = demo-extra\n"
        "\tarch = any\n"
        "\tprovides = demo\n"
        "\tprovides = libdemo.so=4-64\n",
        encoding="utf-8",
    )
    diagnostics: list[Any] = []
    value = tool.inspect_local_input(path, readelf="readelf", no_elf=True, diagnostics=diagnostics)
    assert value.kind == "srcinfo"
    assert len(value.records) == 3
    assert [record.name for record in value.records] == ["demo", "demo", "demo-extra"]
    assert {record.version for record in value.records} == {"1:1.2.3-2"}
    assert [record.architecture for record in value.records] == ["x86_64", "aarch64", "any"]
    assert all(
        [item.raw for item in record.dependencies["make"]] == ["base-tool"]
        for record in value.records
    )
    assert len(value.records[-1].provides) == 2
    assert len(value.root_uids) == 3
    assert not diagnostics


@pytest.mark.parametrize(
    ("raw", "name", "operator", "version", "description"),
    [
        ("foo", "foo", None, None, None),
        ("foo>=1.2: needed", "foo", ">=", "1.2", "needed"),
        ("foo<=1.2", "foo", "<=", "1.2", None),
        ("foo>1.2", "foo", ">", "1.2", None),
        ("foo<1.2", "foo", "<", "1.2", None),
        ("foo=1.2", "foo", "=", "1.2", None),
        # RLPM searches '<' before '>' and '=' rather than taking the first token.
        ("foo>1<2: description", "foo>1", "<", "2", "description"),
        ("foo>=alpha:1.0: explanation", "foo", ">=", "alpha:1.0", "explanation"),
    ],
)
def test_relation_parsing(
    raw: str, name: str, operator: str | None, version: str | None, description: str | None
) -> None:
    relation = tool.parse_relation(raw)
    assert (relation.name, relation.operator, relation.version, relation.description) == (
        name,
        operator,
        version,
        description,
    )
    assert relation.raw == raw


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("2:1.0-1", "1:99.0-9", 1),
        ("0:1.10-1", "0:1.2-1", 1),
        ("0:1.001-1", "0:1.1-1", 0),
        ("0:1.0alpha-1", "0:1.0-1", -1),
        ("0:1.0", "0:1.0-99", 0),
        ("18446744073709551616:1.0", "18446744073709551615:1.0", 1),
        ("alpha:1.0", "alpha.1.0", 0),
        ("+1:1.0", "1:1.0", -1),
        ("1.0-", "1.0-a", 1),
        ("1+git", "1.git", 0),
        ("1..0", "1.0", 1),
        ("1a", "1", -1),
        ("1", "1a", 1),
        ("1-2-3", "1-2-4", -1),
        ("1:2:3-4", "1:2.3-4", 0),
        ("1::", "1:", 1),
        ("1-00000000000000000000000000000000002", "1-1", 1),
        ("1\t2", "1.2", 0),
    ],
)
def test_rlpm_version_order(left: str, right: str, expected: int) -> None:
    assert tool.compare_versions(left, right) == expected
    assert tool.compare_versions(right, left) == -expected
    assert tool.compare_versions(left, left) == 0


def test_literal_then_provision_resolution() -> None:
    literal = make_record("foo", "1.0-1")
    provider = make_record("other", provides=["foo=1.0-1"])
    report = resolve([literal, provider], "foo=1.0-1")
    assert report.status == "resolved"
    assert report.candidates[0].via == "literal"

    bare = make_record("other", provides=["foo"])
    report = resolve([bare], "foo>=1.0")
    assert report.status == "bare_only_provider"
    report = resolve([bare], "foo")
    assert report.status == "resolved"
    assert report.candidates[0].via == "provides"

    equality = make_record("other", provides=["foo=1.0-1"])
    report = resolve([equality], "foo>=1.0")
    assert report.status == "resolved"
    assert report.candidates[0].via == "provides"
    report = resolve([equality], "foo>2.0")
    assert report.status == "version_mismatch"


def test_ambiguous_and_malformed_requirements() -> None:
    first = make_record("one", provides=["foo=1.0-1"], source="test:one")
    second = make_record("two", provides=["foo=1.0-1"], source="test:two")
    assert resolve([first, second], "foo").status == "ambiguous"
    assert resolve([first], "foo>=").status == "malformed"
    assert resolve([first], "").status == "malformed"


def test_any_requirement_can_use_native_candidate() -> None:
    requiring = make_record("root", arch="any", source="test:root-any")
    candidate = make_record("foo", arch="x86_64", source="test:foo")
    catalog = tool.Catalog()
    catalog.add(requiring)
    catalog.add(candidate)
    report = tool.resolve_from_catalog(catalog, requiring, tool.parse_relation("foo"), "runtime")
    assert report.status == "resolved"


def test_unversioned_requirement_matches_versionless_literal() -> None:
    candidate = make_record("foo", source="test:foo")
    candidate.version = None
    report = resolve([candidate], "foo")
    assert report.status == "resolved"
    assert report.candidates[0].via == "literal"


def test_unknown_requirement_architecture_is_not_assumed() -> None:
    requiring = make_record("root", source="test:root")
    requiring.architecture = None
    candidate = make_record("foo", arch="x86_64", source="test:foo")
    catalog = tool.Catalog()
    catalog.add(requiring)
    catalog.add(candidate)
    report = tool.resolve_from_catalog(catalog, requiring, tool.parse_relation("foo"), "runtime")
    assert report.status == "architecture_unknown"


def test_elf64_same_class_does_not_cross_isa_labels() -> None:
    requiring = make_record("root")
    requiring.elf = [tool.ElfEvidence("usr/bin/root", "ELF64")]
    candidate = make_record("foo", arch="aarch64", source="test:foo")
    candidate.elf = [tool.ElfEvidence("usr/bin/foo", "ELF64")]
    catalog = tool.Catalog()
    catalog.add(requiring)
    catalog.add(candidate)
    report = tool.resolve_from_catalog(catalog, requiring, tool.parse_relation("foo"), "runtime")
    assert report.status == "architecture_mismatch"


def test_elf32_evidence_identifies_lib32_provider() -> None:
    requiring = make_record("root32", arch="i686", source="test:root32")
    requiring.elf = [tool.ElfEvidence("usr/bin/root32", "ELF32")]
    candidate = make_record("foo", arch="x86_64", source="test:foo32")
    candidate.elf = [tool.ElfEvidence("usr/lib/libfoo.so", "ELF32")]
    catalog = tool.Catalog()
    catalog.add(requiring)
    catalog.add(candidate)
    report = tool.resolve_from_catalog(catalog, requiring, tool.parse_relation("foo"), "runtime")
    assert report.status == "resolved"

    candidate.elf = [tool.ElfEvidence("usr/lib/libfoo.so", "ELF64")]
    report = tool.resolve_from_catalog(catalog, requiring, tool.parse_relation("foo"), "runtime")
    assert report.status == "architecture_mismatch"


def test_missing_srcinfo_version_does_not_invent_one() -> None:
    diagnostics: list[Any] = []
    block = tool.MetadataBlock(fields={"pkgname": ["demo"], "pkgrel": ["1"]}, format="srcinfo")
    records = tool.records_from_block(
        block, source="fixture", source_index=0, diagnostics=diagnostics
    )
    assert records[0].version is None
    assert any(item.code == "missing_pkgver" and item.fatal for item in diagnostics)


def test_elf_output_keeps_soname_and_needed_separate() -> None:
    output = (
        "ELF Header:\n  Class: ELF32\n"
        "Dynamic section at offset 0x20 contains 2 entries:\n"
        "  0x1 (NEEDED) Shared library: [libfoo.so.4]\n"
        "  0xe (SONAME) Library soname: [libfoo.so=4-64]\n"
    )
    elf_class, soname, needed, dynamic = tool.parse_readelf_output(output)
    assert elf_class == "ELF32"
    assert soname == ["libfoo.so=4-64"]
    assert needed == ["libfoo.so.4"]
    assert dynamic is True
    assert tool.parse_readelf_output("There is no dynamic section in this file.")[3] is False


def test_elf_inspection_and_readelf_failure(tmp_path: Path, monkeypatch: Any) -> None:
    path = tmp_path / "payload"
    path.write_bytes(b"\x7fELF\x01\x02\x03\x04")
    output = "Class: ELF32\nDynamic section:\n  (NEEDED) Shared library: [libc.so.6]\n"

    def successful(command: Sequence[str], *, source: str, diagnostics: list[Any]) -> Any:
        del source, diagnostics
        return subprocess.CompletedProcess(command, 0, stdout=output, stderr="")

    monkeypatch.setattr(tool, "run_capture", successful)
    diagnostics: list[Any] = []
    evidence = tool.inspect_elf_path(
        path, "usr/lib/payload", readelf="readelf", source="fixture", diagnostics=diagnostics
    )
    assert evidence is not None
    assert evidence.elf_class == "ELF32"
    assert evidence.needed == ["libc.so.6"]
    assert evidence.soname == []

    def failed(command: Sequence[str], *, source: str, diagnostics: list[Any]) -> Any:
        del source, diagnostics
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="readelf failed")

    monkeypatch.setattr(tool, "run_capture", failed)
    diagnostics = []
    evidence = tool.inspect_elf_path(
        path, "usr/lib/payload", readelf="readelf", source="fixture", diagnostics=diagnostics
    )
    assert evidence is not None
    assert evidence.error == "readelf failed"
    assert any(item.code == "readelf_failed" for item in diagnostics)


def test_payload_only_root_and_cli_json(tmp_path: Path, capsys: Any) -> None:
    root = tmp_path / "install"
    (root / "usr/bin").mkdir(parents=True)
    (root / "usr/bin/demo").write_text("not an ELF", encoding="utf-8")
    assert tool.main([str(root), "--json", "--no-elf"]) == 0
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    record = report["packages"][0]
    assert record["payload_only"] is True
    assert record["metadata_present"] is False
    assert record["payload_files"] == ["usr/bin/demo"]
    assert report["mode"] == "local"
    assert any(item["code"] == "payload_only" for item in report["diagnostics"])
    assert "payload_only" in captured.err


def test_bare_name_is_local_and_missing_is_fatal(capsys: Any) -> None:
    # A bare name is treated as a local path, never as a package lookup.
    assert tool.main(["not-a-local-package", "--json", "--no-elf"]) == 1
    captured = capsys.readouterr()
    report = json.loads(captured.out)
    assert report["inputs"][0]["kind"] == "missing"
    assert any(item["code"] == "input_not_found" for item in report["diagnostics"])
    assert "input_not_found" in captured.err


def test_missing_srcinfo_never_executes_pkgbuild(tmp_path: Path) -> None:
    recipe = tmp_path / "recipe"
    recipe.mkdir()
    marker = tmp_path / "executed"
    (recipe / "PKGBUILD").write_text(f"touch {marker}\n", encoding="utf-8")
    diagnostics: list[Any] = []
    value = tool.inspect_local_input(
        recipe, readelf="readelf", no_elf=True, diagnostics=diagnostics
    )
    assert value.kind == "recipe"
    assert not marker.exists()
    assert any(item.code == "missing_srcinfo" and item.fatal for item in diagnostics)


def test_recipe_directory_reads_generated_srcinfo(tmp_path: Path, capsys: Any) -> None:
    recipe = tmp_path / "recipe"
    recipe.mkdir()
    marker = tmp_path / "executed"
    (recipe / "PKGBUILD").write_text(f"touch {marker}\n", encoding="utf-8")
    (recipe / ".SRCINFO").write_text(
        "pkgbase = demo\n\tpkgver = 1.0\n\tpkgrel = 1\n\tarch = x86_64\n\npkgname = demo\n",
        encoding="utf-8",
    )
    assert tool.main([str(recipe), "--json", "--no-elf"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["inputs"][0]["kind"] == "recipe"
    assert report["packages"][0]["name"] == "demo"
    assert not any(item["code"] == "input_failed" for item in report["diagnostics"])
    assert not marker.exists()


def test_srcinfo_empty_override_and_arch_specific_fields(tmp_path: Path) -> None:
    path = tmp_path / ".SRCINFO"
    path.write_text(
        "pkgbase = demo\n"
        "\tpkgver = 1.0\n"
        "\tpkgrel = 1\n"
        "\tarch = x86_64\n"
        "\tarch = aarch64\n"
        "\tdepends = base\n"
        "\tdepends_x86_64 = lib32-foo\n"
        "\tmakedepends_x86_64 = tool-x86\n"
        "\tmakedepends_aarch64 = tool-arm\n"
        "\tprovides_x86_64 = virt-x\n"
        "\tprovides_aarch64 = virt-arm\n"
        "\n"
        "pkgname = demo\n"
        "\n"
        "pkgname = demo-docs\n"
        "\tdepends = \n"
        "\tdepends_x86_64 = \n",
        encoding="utf-8",
    )
    diagnostics: list[Any] = []
    value = tool.inspect_local_input(path, readelf="readelf", no_elf=True, diagnostics=diagnostics)
    assert not diagnostics
    records = value.records
    assert [(record.name, record.architecture) for record in records] == [
        ("demo", "x86_64"),
        ("demo", "aarch64"),
        ("demo-docs", "x86_64"),
        ("demo-docs", "aarch64"),
    ]
    demo_x86, demo_arm, docs_x86, docs_arm = records
    assert [item.raw for item in demo_x86.dependencies["runtime"]] == ["base", "lib32-foo"]
    assert [item.raw for item in demo_x86.dependencies["make"]] == ["tool-x86"]
    assert [item.raw for item in demo_arm.dependencies["runtime"]] == ["base"]
    assert [item.raw for item in demo_arm.dependencies["make"]] == ["tool-arm"]
    assert [item.raw for item in demo_x86.provides] == ["virt-x"]
    assert [item.raw for item in demo_arm.provides] == ["virt-arm"]
    assert docs_x86.dependencies["runtime"] == []
    assert docs_arm.dependencies["runtime"] == []


def test_archive_control_and_payload_separation(tmp_path: Path) -> None:
    archive = write_archive(
        tmp_path / "sample.pkg.tar.zst",
        [
            (".PKGINFO", b"pkgname = demo\npkgver = 1.0-1\narch = x86_64\n"),
            ("usr/bin/demo", b"not an ELF"),
            (".MTREE", b"ignored control"),
        ],
        symlinks={"usr/bin/link": "demo"},
    )
    diagnostics: list[Any] = []
    result = tool.inspect_archive(
        archive,
        source="fixture",
        readelf="readelf",
        no_elf=False,
        diagnostics=diagnostics,
    )
    assert result.metadata_found
    assert result.payload_files == ["usr/bin/demo"]
    assert result.fields["pkgname"] == ["demo"]
    assert result.elf_scanned is True
    assert any(item.code == "archive_nonregular_skipped" for item in diagnostics)
    assert tool.normalize_member_name("../escape") is None
    assert tool.normalize_member_name("/absolute") is None


def test_unsafe_archive_member_is_reported_without_extraction(tmp_path: Path) -> None:
    archive = write_archive(tmp_path / "unsafe.pkg.tar", [("../escape", b"payload")])
    diagnostics: list[Any] = []
    result = tool.inspect_archive(
        archive,
        source="fixture",
        readelf="readelf",
        no_elf=True,
        diagnostics=diagnostics,
    )
    assert not result.metadata_found
    assert result.payload_files == []
    assert any(item.code == "unsafe_archive_member" and item.fatal for item in diagnostics)
    assert not (tmp_path.parent / "escape").exists()


def test_transitive_walks_runtime_only() -> None:
    root = make_record("root", source="test:root")
    middle = make_record("middle", source="test:middle")
    leaf = make_record("leaf", source="test:leaf")
    make_only = make_record("make-only", source="test:make")
    check_only = make_record("check-only", source="test:check")
    optional_only = make_record("optional-only", source="test:optional")
    root.dependencies["runtime"] = [tool.parse_relation("middle")]
    root.dependencies["make"] = [tool.parse_relation("make-only")]
    root.dependencies["check"] = [tool.parse_relation("check-only")]
    root.dependencies["optional"] = [tool.parse_relation("optional-only")]
    middle.dependencies["runtime"] = [tool.parse_relation("leaf")]
    inspector = tool.Inspector(transitive=True, emit_diagnostics=False)
    for record in (root, middle, leaf, make_only, check_only, optional_only):
        inspector.catalog.add(record)
    inspector.build_transitive([root.uid])
    assert [inspector.catalog.get(uid).name for uid in inspector.transitive["nodes"]] == [
        "root",
        "middle",
        "leaf",
    ]
    assert {edge["relation"] for edge in inspector.transitive["edges"]} == {"middle", "leaf"}
    assert "make-only" not in {
        inspector.catalog.get(uid).name for uid in inspector.transitive["nodes"]
    }


def test_transitive_does_not_warn_on_already_queued_nodes() -> None:
    root = make_record("root", source="test:root")
    middle = make_record("middle", source="test:middle")
    branch = make_record("branch", source="test:branch")
    leaf = make_record("leaf", source="test:leaf")
    root.dependencies["runtime"] = [tool.parse_relation("middle"), tool.parse_relation("branch")]
    middle.dependencies["runtime"] = [tool.parse_relation("leaf")]
    branch.dependencies["runtime"] = [tool.parse_relation("leaf")]
    inspector = tool.Inspector(transitive=True, max_transitive=4, emit_diagnostics=False)
    for record in (root, middle, branch, leaf):
        inspector.catalog.add(record)
    inspector.build_transitive([root.uid])
    assert len(inspector.transitive["nodes"]) == 4
    assert not any(item.code == "transitive_limit" for item in inspector.diagnostics)


def test_metadata_difference_is_review_evidence(tmp_path: Path) -> None:
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    first = first_dir / ".PKGINFO"
    second = second_dir / ".PKGINFO"
    first.write_text("pkgname = demo\npkgver = 1.0-1\narch = x86_64\ndepend = foo\n")
    second.write_text("pkgname = demo\npkgver = 2.0-1\narch = x86_64\ndepend = bar\n")
    inspector = tool.Inspector(emit_diagnostics=False)
    inspector.run([first, second])
    assert inspector.comparisons
    assert any(item.code == "metadata_difference" for item in inspector.diagnostics)
    assert any(
        item.code == "metadata_difference" and "not proof of staleness" in item.message
        for item in inspector.diagnostics
    )


def test_human_output_and_diagnostics_stay_on_separate_streams(tmp_path: Path, capsys: Any) -> None:
    path = tmp_path / ".PKGINFO"
    path.write_text("pkgname = demo\npkgver = 1.0-1\narch = x86_64\ndepend = absent\n")
    assert tool.main([str(path), "--no-elf"]) == 0
    captured = capsys.readouterr()
    assert "demo 1.0-1" in captured.out
    assert "absent" in captured.out
    assert "dependency_missing" in captured.err
    assert "dependency_missing" not in captured.out
