#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect local package metadata, dependencies, and ELF evidence read-only.

Inputs may be recipe directories containing a generated ``.SRCINFO``, individual
``.SRCINFO``/``.PKGINFO`` files, package archives, extracted package roots, or
payload-only install trees. Download packages separately and pass the resulting
files to this tool; it never accesses the network, executes a PKGBUILD, builds,
installs, or changes a package database.

Examples::

    scripts/inspect_dependencies.py recipe/.SRCINFO package.pkg.tar.zst
    scripts/inspect_dependencies.py --json --transitive extracted-root
    scripts/inspect_dependencies.py --no-elf package.pkg.tar.zst

The JSON schema is versioned by ``schema_version``. Human output or one JSON
document goes to stdout; diagnostics go to stderr. Declared dependencies and
ELF linkage are separate evidence: equal versions or metadata do not prove that
packages came from the same source.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any, NoReturn

if TYPE_CHECKING:
    from collections.abc import Sequence

PROG = "inspect_dependencies.py"
COMMAND_TIMEOUT = 30.0
MAX_METADATA_BYTES = 1 << 20
ELF_MAGIC = b"\x7fELF"
ELF_HEADER_SIZE = 4
ELF_HEADER_READ_SIZE = 5
CONTROL_FILES = {".PKGINFO", ".BUILDINFO", ".MTREE", ".INSTALL", ".CHANGELOG"}
RELATION_CATEGORIES = ("runtime", "make", "check", "optional")
RAW_JSON_FIELDS = {
    "pkgname",
    "pkgbase",
    "pkgver",
    "pkgrel",
    "epoch",
    "arch",
    "depend",
    "depends",
    "makedepend",
    "makedepends",
    "checkdepend",
    "checkdepends",
    "optdepend",
    "optdepends",
    "provides",
}
EVIDENCE_NOTE = (
    "Declared metadata and ELF linkage are separate evidence. Equal versions, "
    "build dates, or metadata do not prove that packages came from the same source."
)

type FieldMap = dict[str, list[str]]
type JsonObject = dict[str, Any]


@dataclass(frozen=True, slots=True)
class Diagnostic:
    """A stable, machine-readable diagnostic."""

    code: str
    message: str
    source: str | None = None
    severity: str = "warning"
    fatal: bool = False

    def as_dict(self) -> JsonObject:
        """Return the JSON representation."""
        return {
            "code": self.code,
            "message": self.message,
            "source": self.source,
            "severity": self.severity,
            "fatal": self.fatal,
        }


def add_diagnostic(  # noqa: PLR0913
    destination: list[Diagnostic],
    code: str,
    message: str,
    *,
    source: str | None = None,
    severity: str = "warning",
    fatal: bool = False,
) -> None:
    """Append a diagnostic without writing to an output stream."""
    destination.append(Diagnostic(code, message, source, severity, fatal))


@dataclass(frozen=True, slots=True)
class Relation:
    """A raw package relation and its RLPM-compatible representation."""

    raw: str
    name: str
    operator: str | None = None
    version: str | None = None
    description: str | None = None
    error: str | None = None

    @property
    def malformed(self) -> bool:
        """Whether this relation cannot form a safe package constraint."""
        return (
            self.error is not None
            or not self.name
            or (self.operator is not None and self.version == "")
        )

    def matches_version(self, version: str) -> bool:
        """Apply this relation's constraint using RLPM version ordering."""
        if self.operator is None:
            return True
        comparison = compare_versions(version, self.version or "")
        return {
            "=": comparison == 0,
            ">=": comparison >= 0,
            "<=": comparison <= 0,
            ">": comparison > 0,
            "<": comparison < 0,
        }[self.operator]

    def as_dict(self) -> JsonObject:
        """Return raw and parsed fields, including malformed relations."""
        return {
            "raw": self.raw,
            "name": self.name,
            "operator": self.operator,
            "version": self.version,
            "description": self.description,
            "error": self.error,
        }


def parse_relation(raw: str) -> Relation:
    """Parse like RLPM, including comparator precedence and descriptions."""
    specification, separator, description = raw.partition(": ")
    name = specification
    operator: str | None = None
    version: str | None = None
    # RLPM searches '<', then '>', then '='; this is not first-token parsing.
    for candidate in ("<", ">", "="):
        index = specification.find(candidate)
        if index < 0:
            continue
        name = specification[:index]
        inclusive = candidate != "=" and specification[index + 1 : index + 2] == "="
        version = specification[index + (2 if inclusive else 1) :]
        if candidate == "<":
            operator = "<=" if inclusive else "<"
        elif candidate == ">":
            operator = ">=" if inclusive else ">"
        else:
            operator = "="
        break
    return Relation(
        raw=raw,
        name=name,
        operator=operator,
        version=version,
        description=description if separator else None,
        error="embedded NUL" if "\0" in raw else None,
    )


def _as_bytes(value: str) -> bytes:
    """Encode metadata using the byte-oriented C-locale comparison contract."""
    return value.encode("utf-8", "surrogateescape")


def _is_digit(value: int) -> bool:
    return ord("0") <= value <= ord("9")


def _is_alpha(value: int) -> bool:
    return ord("A") <= value <= ord("Z") or ord("a") <= value <= ord("z")


def _is_alphanumeric(value: int) -> bool:
    return _is_digit(value) or _is_alpha(value)


def _version_parts(value: bytes) -> tuple[bytes, bytes, bytes | None]:
    """Split a raw version exactly as RLPM's permissive parseParts does."""
    digits_end = 0
    while digits_end < len(value) and _is_digit(value[digits_end]):
        digits_end += 1
    has_epoch = digits_end < len(value) and value[digits_end] == ord(":")
    version_start = digits_end + 1 if has_epoch else 0
    release_separator = value.rfind(b"-", digits_end)
    epoch = value[:digits_end] if has_epoch and digits_end != 0 else b"0"
    pkgver = value[version_start : release_separator if release_separator >= 0 else len(value)]
    pkgrel = value[release_separator + 1 :] if release_separator >= 0 else None
    return epoch, pkgver, pkgrel


def _compare_bytes(left: bytes, right: bytes) -> int:
    shared = min(len(left), len(right))
    for index in range(shared):
        if left[index] < right[index]:
            return -1
        if left[index] > right[index]:
            return 1
    return (len(left) > len(right)) - (len(left) < len(right))


def _compare_segments(left: bytes, right: bytes) -> int:  # noqa: C901, PLR0912, PLR0911
    """Compare one epoch/pkgver/pkgrel segment using RLPM's byte rules."""
    if left == right:
        return 0
    left_index = right_index = 0
    while left_index < len(left) and right_index < len(right):
        left_separator = left_index
        right_separator = right_index
        while left_index < len(left) and not _is_alphanumeric(left[left_index]):
            left_index += 1
        while right_index < len(right) and not _is_alphanumeric(right[right_index]):
            right_index += 1
        if left_index == len(left) or right_index == len(right):
            break
        left_separator_length = left_index - left_separator
        right_separator_length = right_index - right_separator
        if left_separator_length < right_separator_length:
            return -1
        if left_separator_length > right_separator_length:
            return 1
        numeric = _is_digit(left[left_index])
        left_end = left_index
        right_end = right_index
        if numeric:
            while left_end < len(left) and _is_digit(left[left_end]):
                left_end += 1
            while right_end < len(right) and _is_digit(right[right_end]):
                right_end += 1
        else:
            while left_end < len(left) and _is_alpha(left[left_end]):
                left_end += 1
            while right_end < len(right) and _is_alpha(right[right_end]):
                right_end += 1
        if right_end == right_index:
            return 1 if numeric else -1
        left_significant = left_index
        right_significant = right_index
        if numeric:
            while left_significant < left_end and left[left_significant] == ord("0"):
                left_significant += 1
            while right_significant < right_end and right[right_significant] == ord("0"):
                right_significant += 1
            left_digits = left_end - left_significant
            right_digits = right_end - right_significant
            if left_digits < right_digits:
                return -1
            if left_digits > right_digits:
                return 1
        result = _compare_bytes(left[left_significant:left_end], right[right_significant:right_end])
        if result:
            return result
        left_index = left_end
        right_index = right_end
    left_done = left_index == len(left)
    right_done = right_index == len(right)
    if left_done and right_done:
        return 0
    if left_done:
        return 1 if _is_alpha(right[right_index]) else -1
    if right_done:
        return -1 if _is_alpha(left[left_index]) else 1
    return 1


def compare_versions(left: str, right: str) -> int:
    """Return -1, 0, or 1 using RLPM/libalpm raw version ordering."""
    left_epoch, left_pkgver, left_pkgrel = _version_parts(_as_bytes(left))
    right_epoch, right_pkgver, right_pkgrel = _version_parts(_as_bytes(right))
    for left_part, right_part in ((left_epoch, right_epoch), (left_pkgver, right_pkgver)):
        result = _compare_segments(left_part, right_part)
        if result:
            return result
    if left_pkgrel is not None and right_pkgrel is not None:
        return _compare_segments(left_pkgrel, right_pkgrel)
    # Missing pkgrel values deliberately compare equal to supplied releases.
    return 0


def provision_satisfies(requirement: Relation, provision: Relation) -> bool:
    """Apply RLPM literal/provision matching for one provision."""
    if requirement.malformed or provision.malformed or requirement.name != provision.name:
        return False
    if requirement.operator is None:
        return True
    return provision.operator == "=" and requirement.matches_version(provision.version or "")


@dataclass(slots=True)
class MetadataBlock:
    """One metadata block, with optional package-base inheritance fields."""

    fields: FieldMap
    format: str
    global_fields: FieldMap = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SrcInfoMetadata:
    """Package-base fields and separate split-package blocks."""

    global_fields: FieldMap
    blocks: list[MetadataBlock]


def _assignment(line: str) -> tuple[str, str] | None:
    if "=" not in line:
        return None
    key, value = line.split("=", 1)
    return key.strip(), value.strip()


def _append_field(fields: FieldMap, key: str, value: str) -> None:
    fields.setdefault(key, []).append(value)


def parse_pkginfo(text: str, source: str, diagnostics: list[Diagnostic]) -> MetadataBlock:
    """Parse .PKGINFO without executing or interpreting shell syntax."""
    fields: FieldMap = {}
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        assignment = _assignment(raw_line)
        if assignment is None:
            add_diagnostic(
                diagnostics,
                "malformed_pkginfo",
                f"line {line_number}: expected key = value",
                source=source,
            )
            continue
        key, value = assignment
        if not key:
            add_diagnostic(
                diagnostics,
                "malformed_pkginfo",
                f"line {line_number}: empty key",
                source=source,
            )
            continue
        _append_field(fields, key, value)
    return MetadataBlock(fields=fields, format="pkginfo")


def parse_srcinfo(text: str, source: str, diagnostics: list[Diagnostic]) -> SrcInfoMetadata:
    """Parse generated .SRCINFO while retaining every pkgname block."""
    global_fields: FieldMap = {}
    blocks: list[MetadataBlock] = []
    current: MetadataBlock | None = None
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        assignment = _assignment(raw_line)
        top_level = not raw_line[:1].isspace()
        if assignment is None:
            add_diagnostic(
                diagnostics,
                "malformed_srcinfo",
                f"line {line_number}: expected key = value",
                source=source,
            )
            continue
        key, value = assignment
        if top_level and key == "pkgname":
            current = MetadataBlock(fields={"pkgname": [value]}, format="srcinfo")
            blocks.append(current)
            if not value:
                add_diagnostic(
                    diagnostics,
                    "malformed_srcinfo",
                    f"line {line_number}: empty pkgname",
                    source=source,
                    fatal=True,
                )
            continue
        if top_level and current is not None:
            add_diagnostic(
                diagnostics,
                "malformed_srcinfo",
                f"line {line_number}: unexpected top-level {key!r}",
                source=source,
            )
            continue
        if not key:
            add_diagnostic(
                diagnostics,
                "malformed_srcinfo",
                f"line {line_number}: empty key",
                source=source,
            )
            continue
        target = current.fields if current is not None else global_fields
        _append_field(target, key, value)
    if not blocks:
        add_diagnostic(
            diagnostics,
            "missing_pkgname",
            "no pkgname blocks in .SRCINFO",
            source=source,
            fatal=True,
        )
    return SrcInfoMetadata(global_fields=global_fields, blocks=blocks)


def _last(fields: FieldMap, key: str) -> str | None:
    values = fields.get(key)
    return values[-1] if values else None


def _srcinfo_version(fields: FieldMap) -> str | None:
    pkgver = _last(fields, "pkgver")
    if pkgver is None:
        return None
    version = pkgver
    epoch = _last(fields, "epoch")
    pkgrel = _last(fields, "pkgrel")
    if epoch is not None:
        version = f"{epoch}:{version}"
    if pkgrel is not None:
        version = f"{version}-{pkgrel}"
    return version


def _relation_key(format_name: str, category: str) -> str:
    if format_name == "pkginfo":
        return {
            "runtime": "depend",
            "make": "makedepend",
            "check": "checkdepend",
            "optional": "optdepend",
        }[category]
    return {
        "runtime": "depends",
        "make": "makedepends",
        "check": "checkdepends",
        "optional": "optdepends",
    }[category]


def _relation_values(
    fields: FieldMap, format_name: str, key: str, architecture: str | None
) -> list[str]:
    """Combine base and architecture-specific relation fields from .SRCINFO."""
    values = list(fields.get(key, []))
    if format_name == "srcinfo" and architecture not in (None, "any"):
        values.extend(fields.get(f"{key}_{architecture}", []))
    return values


def _parse_relations(
    values: list[str], *, source: str, diagnostics: list[Diagnostic]
) -> list[Relation]:
    result: list[Relation] = []
    for raw in values:
        # Generated .SRCINFO uses an empty assignment to clear inherited arrays.
        if not raw:
            continue
        relation = parse_relation(raw)
        if relation.malformed:
            add_diagnostic(
                diagnostics,
                "malformed_relation",
                f"invalid relation {raw!r}",
                source=source,
            )
        result.append(relation)
    return result


@dataclass(slots=True)
class ElfEvidence:
    """Raw ELF header/dynamic evidence for one payload file."""

    path: str
    elf_class: str | None
    soname: list[str] = field(default_factory=list)
    needed: list[str] = field(default_factory=list)
    dynamic_section: bool | None = None
    error: str | None = None

    def as_dict(self) -> JsonObject:
        """Return ELF evidence without converting names to relations."""
        return {
            "path": self.path,
            "class": self.elf_class,
            "soname": self.soname,
            "needed": self.needed,
            "dynamic_section": self.dynamic_section,
            "error": self.error,
        }


@dataclass(slots=True)
class CandidateMatch:
    """One possible satisfying package and the evidence used to select it."""

    record: PackageRecord
    via: str
    provision: Relation | None = None

    def as_dict(self) -> JsonObject:
        """Return a candidate reference rather than a filesystem path."""
        return {
            "id": self.record.uid,
            "name": self.record.name,
            "version": self.record.version,
            "repository": self.record.repository,
            "repo_architecture": self.record.repo_architecture,
            "architecture": self.record.architecture,
            "via": self.via,
            "provision": self.provision.raw if self.provision else None,
            "elf_classes": list(self.record.elf_classes),
        }


@dataclass(slots=True)
class RequirementReport:
    """The resolution result for one declared relation."""

    kind: str
    relation: Relation
    status: str
    candidates: list[CandidateMatch] = field(default_factory=list)
    reason: str | None = None

    def as_dict(self) -> JsonObject:
        """Return a stable requirement report."""
        return {
            "kind": self.kind,
            "relation": self.relation.as_dict(),
            "status": self.status,
            "candidates": [candidate.as_dict() for candidate in self.candidates],
            "reason": self.reason,
        }


@dataclass(slots=True)
class PackageRecord:
    """Normalized metadata and optional payload evidence for one package."""

    uid: str
    name: str | None
    version: str | None
    architecture: str | None
    source: str
    metadata_format: str | None
    metadata_present: bool = True
    payload_only: bool = False
    # Local files do not assert a repository; these keys remain explicit.
    repository: str | None = None
    repo_architecture: str | None = None
    dependencies: dict[str, list[Relation]] = field(
        default_factory=lambda: {category: [] for category in RELATION_CATEGORIES}
    )
    provides: list[Relation] = field(default_factory=list)
    raw_fields: FieldMap = field(default_factory=dict)
    payload_files: list[str] = field(default_factory=list)
    elf: list[ElfEvidence] = field(default_factory=list)
    elf_scanned: bool = False
    requirements: list[RequirementReport] = field(default_factory=list)
    requirements_analyzed: bool = False

    @property
    def elf_classes(self) -> tuple[str, ...]:
        """Return distinct observed ELF classes, never infer them from filenames."""
        return tuple(sorted({item.elf_class for item in self.elf if item.elf_class}))

    @property
    def unique_elf_class(self) -> str | None:
        """Return the only observed class, or None for mixed/unknown payloads."""
        classes = self.elf_classes
        return classes[0] if len(classes) == 1 else None

    def as_dict(self) -> JsonObject:
        """Return the stable package JSON representation."""
        return {
            "id": self.uid,
            "name": self.name,
            "version": self.version,
            "architecture": self.architecture,
            "repository": self.repository,
            "repo_architecture": self.repo_architecture,
            "source": self.source,
            "metadata_format": self.metadata_format,
            "metadata_present": self.metadata_present,
            "payload_only": self.payload_only,
            "metadata_fields": {
                key: value for key, value in self.raw_fields.items() if key in RAW_JSON_FIELDS
            },
            "dependencies": {
                category: [relation.as_dict() for relation in self.dependencies[category]]
                for category in RELATION_CATEGORIES
            },
            "provides": [relation.as_dict() for relation in self.provides],
            "payload_files": self.payload_files,
            "elf_scanned": self.elf_scanned,
            "elf": [item.as_dict() for item in self.elf],
            "requirements_analyzed": self.requirements_analyzed,
            "requirements": [requirement.as_dict() for requirement in self.requirements],
        }


def records_from_block(
    block: MetadataBlock,
    *,
    source: str,
    source_index: int,
    diagnostics: list[Diagnostic],
) -> list[PackageRecord]:
    """Convert one metadata block to one record per declared architecture."""
    fields = {key: list(values) for key, values in block.global_fields.items()}
    # Package-local fields, including explicitly empty ones, override the base.
    fields.update({key: list(values) for key, values in block.fields.items()})
    name = _last(fields, "pkgname")
    if not name:
        add_diagnostic(
            diagnostics,
            "missing_pkgname",
            "metadata has no usable pkgname",
            source=source,
            fatal=True,
        )
    pkgver = _last(fields, "pkgver")
    version = (
        (_srcinfo_version(fields) if block.format == "srcinfo" else pkgver) if pkgver else None
    )
    if not pkgver:
        add_diagnostic(
            diagnostics,
            "missing_pkgver",
            f"metadata for {name or 'unknown'} has no version",
            source=source,
            fatal=True,
        )
    raw_architectures = fields.get("arch", [])
    architectures: list[str | None] = (
        list(dict.fromkeys(raw_architectures)) if raw_architectures else [None]
    )
    records: list[PackageRecord] = []
    for architecture_value in architectures:
        architecture = architecture_value
        if architecture == "":
            add_diagnostic(
                diagnostics,
                "malformed_architecture",
                "empty arch field",
                source=source,
            )
            architecture = None
        uid = f"{source}#{source_index}:{architecture or 'unknown'}"
        dependencies: dict[str, list[Relation]] = {}
        for category in RELATION_CATEGORIES:
            key = _relation_key(block.format, category)
            dependencies[category] = _parse_relations(
                _relation_values(fields, block.format, key, architecture),
                source=source,
                diagnostics=diagnostics,
            )
        provides = _parse_relations(
            _relation_values(fields, block.format, "provides", architecture),
            source=source,
            diagnostics=diagnostics,
        )
        records.append(
            PackageRecord(
                uid=uid,
                name=name or None,
                version=version or None,
                architecture=architecture,
                source=source,
                metadata_format=block.format,
                dependencies=dependencies,
                provides=provides,
                raw_fields=fields,
            )
        )
    return records


def payload_only_record(source: str) -> PackageRecord:
    """Make an explicitly payload-only record with no invented identity."""
    return PackageRecord(
        uid=f"{source}#0:payload",
        name=None,
        version=None,
        architecture=None,
        source=source,
        metadata_format=None,
        metadata_present=False,
        payload_only=True,
    )


@dataclass(slots=True)
class ArchiveInspection:
    """Metadata and payload evidence read from an archive."""

    fields: FieldMap | None = None
    metadata_found: bool = False
    payload_files: list[str] = field(default_factory=list)
    elf: list[ElfEvidence] = field(default_factory=list)
    elf_scanned: bool = False
    failed: bool = False


@dataclass(slots=True)
class LocalInput:
    """The packages and primary roots supplied by one local input."""

    label: str
    kind: str
    records: list[PackageRecord] = field(default_factory=list)
    root_uids: list[str] = field(default_factory=list)
    metadata_present: bool = False
    payload_only: bool = False

    def as_dict(self) -> JsonObject:
        """Return input metadata without duplicated package payloads."""
        return {
            "input": self.label,
            "kind": self.kind,
            "metadata_present": self.metadata_present,
            "payload_only": self.payload_only,
            "packages": [record.uid for record in self.records],
            "roots": self.root_uids,
        }


def _command_environment() -> dict[str, str]:
    environment = os.environ.copy()
    environment["LC_ALL"] = "C"
    return environment


def run_capture(
    command: Sequence[str], *, source: str, diagnostics: list[Diagnostic]
) -> subprocess.CompletedProcess[str] | None:
    """Run a bounded, non-shell command and capture text for a parser."""
    executable = shutil.which(command[0])
    if executable is None:
        add_diagnostic(
            diagnostics,
            "command_unavailable",
            f"required command not found: {command[0]}",
            source=source,
            fatal=True,
        )
        return None
    try:
        return subprocess.run(  # noqa: S603
            [executable, *command[1:]],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=COMMAND_TIMEOUT,
            env=_command_environment(),
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        add_diagnostic(
            diagnostics,
            "command_failed",
            f"{command[0]}: {error}",
            source=source,
        )
        return None


def normalize_member_name(name: str) -> str | None:
    """Return a safe relative POSIX payload name, or None for an unsafe name."""
    if not name or "\0" in name or "\n" in name or "\r" in name or name.startswith("/"):
        return None
    parts: list[str] = []
    for part in PurePosixPath(name).parts:
        if part in ("", "."):
            continue
        if part == "..":
            return None
        parts.append(part)
    if not parts:
        return None
    return PurePosixPath(*parts).as_posix()


def parse_readelf_output(output: str) -> tuple[str | None, list[str], list[str], bool | None]:
    """Parse readelf header and dynamic entries without merging SONAME/NEEDED."""
    class_match = re.search(r"^\s*Class:\s*(ELF32|ELF64)\s*$", output, re.MULTILINE)
    elf_class = class_match.group(1) if class_match else None
    soname: list[str] = []
    needed: list[str] = []
    for line in output.splitlines():
        match = re.search(r"\((NEEDED|SONAME)\).*?\[([^]]*)\]", line)
        if match is None:
            continue
        if match.group(1) == "SONAME":
            soname.append(match.group(2))
        else:
            needed.append(match.group(2))
    lowered = output.lower()
    if "dynamic section" in lowered and "no dynamic section" not in lowered:
        dynamic_section: bool | None = True
    elif "no dynamic section" in lowered:
        dynamic_section = False
    else:
        dynamic_section = None
    return elf_class, soname, needed, dynamic_section


def inspect_elf_path(
    path: Path,
    display_path: str,
    *,
    readelf: str,
    source: str,
    diagnostics: list[Diagnostic],
) -> ElfEvidence | None:
    """Inspect one regular file if it has an ELF magic header."""
    try:
        with path.open("rb") as handle:
            header = handle.read(ELF_HEADER_READ_SIZE)
    except OSError as error:
        add_diagnostic(
            diagnostics,
            "payload_read_failed",
            f"{display_path}: {error}",
            source=source,
        )
        return None
    if len(header) < ELF_HEADER_SIZE or header[:ELF_HEADER_SIZE] != ELF_MAGIC:
        return None
    header_class = (
        {1: "ELF32", 2: "ELF64"}.get(header[4]) if len(header) >= ELF_HEADER_READ_SIZE else None
    )
    result = run_capture(
        [readelf, "-h", "-d", str(path)],
        source=f"{source}:{display_path}",
        diagnostics=diagnostics,
    )
    if result is None:
        return ElfEvidence(display_path, header_class, error="readelf could not be run")
    output = result.stdout + result.stderr
    parsed_class, soname, needed, dynamic_section = parse_readelf_output(output)
    error = None if result.returncode == 0 else (result.stderr.strip() or "readelf failed")
    if result.returncode != 0:
        add_diagnostic(
            diagnostics,
            "readelf_failed",
            f"{display_path}: {error}",
            source=source,
        )
    elif dynamic_section is False:
        add_diagnostic(
            diagnostics,
            "elf_no_dynamic_section",
            f"{display_path}: no dynamic section; NEEDED/SONAME absence is not proven",
            source=source,
            severity="info",
        )
    return ElfEvidence(
        path=display_path,
        elf_class=parsed_class or header_class,
        soname=soname,
        needed=needed,
        dynamic_section=dynamic_section,
        error=error,
    )


def _read_archive_metadata(
    archive: tarfile.TarFile,
    member: tarfile.TarInfo,
    *,
    source: str,
    diagnostics: list[Diagnostic],
) -> bytes | None:
    """Read one bounded control member without extracting it to disk."""
    if member.size > MAX_METADATA_BYTES:
        add_diagnostic(
            diagnostics,
            "pkginfo_too_large",
            f"{member.name} exceeds the metadata size limit",
            source=source,
            fatal=True,
        )
        return None
    extracted = archive.extractfile(member)
    if extracted is None:
        add_diagnostic(
            diagnostics,
            "archive_read_failed",
            f"could not read {member.name!r}",
            source=source,
        )
        return None
    try:
        with extracted:
            data = extracted.read(MAX_METADATA_BYTES + 1)
    except (OSError, tarfile.TarError) as error:
        add_diagnostic(
            diagnostics,
            "archive_read_failed",
            f"could not read {member.name!r}: {error}",
            source=source,
        )
        return None
    if len(data) > MAX_METADATA_BYTES:
        add_diagnostic(
            diagnostics,
            "pkginfo_too_large",
            f"{member.name} exceeds the metadata size limit",
            source=source,
            fatal=True,
        )
        return None
    return data


def _inspect_archive_elf(  # noqa: PLR0913
    archive: tarfile.TarFile,
    member: tarfile.TarInfo,
    display_path: str,
    temporary_directory: Path,
    counter: int,
    *,
    readelf: str,
    source: str,
    diagnostics: list[Diagnostic],
) -> ElfEvidence | None:
    """Inspect one regular archive member only if it has an ELF header."""
    extracted = archive.extractfile(member)
    if extracted is None:
        add_diagnostic(
            diagnostics,
            "archive_read_failed",
            f"could not read {member.name!r}",
            source=source,
        )
        return None
    temporary_path = temporary_directory / f"elf-{counter}.bin"
    try:
        with extracted:
            header = extracted.read(ELF_HEADER_READ_SIZE)
            if len(header) < ELF_HEADER_SIZE or header[:ELF_HEADER_SIZE] != ELF_MAGIC:
                return None
            with temporary_path.open("wb") as output:
                output.write(header)
                shutil.copyfileobj(extracted, output)
    except (OSError, tarfile.TarError) as error:
        add_diagnostic(
            diagnostics,
            "archive_read_failed",
            f"could not read {member.name!r}: {error}",
            source=source,
        )
        temporary_path.unlink(missing_ok=True)
        return None
    try:
        return inspect_elf_path(
            temporary_path,
            display_path,
            readelf=readelf,
            source=source,
            diagnostics=diagnostics,
        )
    finally:
        temporary_path.unlink(missing_ok=True)


def inspect_archive(  # noqa: C901
    archive_path: Path,
    *,
    source: str,
    readelf: str,
    no_elf: bool,
    diagnostics: list[Diagnostic],
) -> ArchiveInspection:
    """Read package metadata and safely inspect regular archive payload files."""
    result = ArchiveInspection()
    nonregular = 0
    with tempfile.TemporaryDirectory(prefix="devario-inspect-elf-") as raw:
        temporary_directory = Path(raw)
        counter = 0
        try:
            with tarfile.open(archive_path, mode="r|*") as archive:
                for member in archive:
                    normalized = normalize_member_name(member.name)
                    if normalized is None:
                        add_diagnostic(
                            diagnostics,
                            "unsafe_archive_member",
                            f"unsafe archive member {member.name!r}",
                            source=source,
                            fatal=True,
                        )
                    if not member.isreg() and not member.isdir():
                        nonregular += 1
                    if not member.isreg() or normalized is None:
                        continue
                    if normalized == ".PKGINFO":
                        if result.metadata_found:
                            add_diagnostic(
                                diagnostics,
                                "duplicate_pkginfo",
                                "archive has repeated .PKGINFO",
                                source=source,
                            )
                            continue
                        data = _read_archive_metadata(
                            archive, member, source=source, diagnostics=diagnostics
                        )
                        if data is not None:
                            block = parse_pkginfo(
                                data.decode("utf-8", "surrogateescape"),
                                f"{source}:.PKGINFO",
                                diagnostics,
                            )
                            result.fields = block.fields
                            result.metadata_found = True
                        continue
                    if normalized in CONTROL_FILES:
                        continue
                    result.payload_files.append(normalized)
                    if no_elf:
                        continue
                    evidence = _inspect_archive_elf(
                        archive,
                        member,
                        normalized,
                        temporary_directory,
                        counter,
                        readelf=readelf,
                        source=source,
                        diagnostics=diagnostics,
                    )
                    counter += 1
                    if evidence is not None:
                        result.elf.append(evidence)
        except (OSError, tarfile.TarError, EOFError) as error:
            add_diagnostic(
                diagnostics,
                "archive_list_failed",
                f"could not read {archive_path.name}: {error}",
                source=source,
                fatal=True,
            )
            result.failed = True
            return result
    if nonregular:
        add_diagnostic(
            diagnostics,
            "archive_nonregular_skipped",
            f"skipped {nonregular} link/special archive member(s)",
            source=source,
            severity="info",
        )
    result.elf_scanned = not no_elf
    result.payload_files.sort()
    return result


def _payload_files(root: Path) -> list[tuple[Path, str]]:
    """Enumerate regular files without following directory or file symlinks."""
    result: list[tuple[Path, str]] = []
    for directory, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(directory)
        dirnames[:] = sorted(name for name in dirnames if not (current / name).is_symlink())
        for name in sorted(filenames):
            path = current / name
            if path.is_symlink() or not path.is_file():
                continue
            relative = path.relative_to(root).as_posix()
            if relative in CONTROL_FILES:
                continue
            result.append((path, relative))
    return result


def inspect_payload_root(
    root: Path,
    *,
    source: str,
    readelf: str,
    no_elf: bool,
    diagnostics: list[Diagnostic],
) -> tuple[list[str], list[ElfEvidence], bool]:
    """Inspect an extracted root or payload-only install tree read-only."""
    files = _payload_files(root)
    evidence: list[ElfEvidence] = []
    if not no_elf:
        for path, relative in files:
            item = inspect_elf_path(
                path, relative, readelf=readelf, source=source, diagnostics=diagnostics
            )
            if item is not None:
                evidence.append(item)
    return sorted(relative for _, relative in files), evidence, not no_elf


def _read_text(path: Path) -> str:
    with path.open("r", encoding="utf-8", errors="surrogateescape") as handle:
        return handle.read()


def _records_from_srcinfo(
    path: Path, *, source: str, diagnostics: list[Diagnostic]
) -> tuple[list[PackageRecord], list[str], bool]:
    metadata = parse_srcinfo(_read_text(path), source, diagnostics)
    records: list[PackageRecord] = []
    for index, block in enumerate(metadata.blocks):
        inherited = MetadataBlock(
            fields=block.fields, format="srcinfo", global_fields=metadata.global_fields
        )
        records.extend(
            records_from_block(
                inherited, source=source, source_index=index, diagnostics=diagnostics
            )
        )
    # Every split output is a root when the supplied input is the whole recipe.
    return records, [record.uid for record in records], bool(metadata.blocks)


def _attach_payload(
    records: list[PackageRecord], payload: list[str], elf: list[ElfEvidence], *, scanned: bool
) -> None:
    for record in records:
        record.payload_files = payload
        record.elf = elf
        record.elf_scanned = scanned


def inspect_local_input(  # noqa: PLR0911
    path: Path,
    *,
    readelf: str,
    no_elf: bool,
    diagnostics: list[Diagnostic],
) -> LocalInput:
    """Adapt one local path to normalized package records."""
    source = str(path)
    if not path.exists():
        add_diagnostic(
            diagnostics,
            "input_not_found",
            f"local input does not exist: {source}",
            source=source,
            fatal=True,
        )
        return LocalInput(label=source, kind="missing")
    if path.is_dir():
        pkginfo = path / ".PKGINFO"
        srcinfo = path / ".SRCINFO"
        if pkginfo.is_file():
            block = parse_pkginfo(_read_text(pkginfo), f"{source}:.PKGINFO", diagnostics)
            records = records_from_block(
                block, source=source, source_index=0, diagnostics=diagnostics
            )
            payload, elf, scanned = inspect_payload_root(
                path, source=source, readelf=readelf, no_elf=no_elf, diagnostics=diagnostics
            )
            _attach_payload(records, payload, elf, scanned=scanned)
            return LocalInput(
                label=source,
                kind="package-root",
                records=records,
                root_uids=[record.uid for record in records],
                metadata_present=True,
            )
        if srcinfo.is_file():
            records, roots, present = _records_from_srcinfo(
                srcinfo, source=source, diagnostics=diagnostics
            )
            return LocalInput(
                label=source,
                kind="recipe",
                records=records,
                root_uids=roots,
                metadata_present=present,
            )
        if (path / "PKGBUILD").exists():
            add_diagnostic(
                diagnostics,
                "missing_srcinfo",
                "recipe has PKGBUILD but no generated .SRCINFO; PKGBUILD was not executed",
                source=source,
                fatal=True,
            )
            return LocalInput(label=source, kind="recipe")
        record = payload_only_record(source)
        payload, elf, scanned = inspect_payload_root(
            path, source=source, readelf=readelf, no_elf=no_elf, diagnostics=diagnostics
        )
        _attach_payload([record], payload, elf, scanned=scanned)
        add_diagnostic(
            diagnostics,
            "payload_only",
            "install tree has no .PKGINFO; declared dependency metadata is unavailable",
            source=source,
            severity="info",
        )
        return LocalInput(
            label=source,
            kind="payload-only",
            records=[record],
            root_uids=[record.uid],
            payload_only=True,
        )
    if path.name in (".SRCINFO", ".PKGINFO"):
        if path.name == ".SRCINFO":
            records, roots, present = _records_from_srcinfo(
                path, source=source, diagnostics=diagnostics
            )
            return LocalInput(
                label=source,
                kind="srcinfo",
                records=records,
                root_uids=roots,
                metadata_present=present,
            )
        block = parse_pkginfo(_read_text(path), source, diagnostics)
        records = records_from_block(block, source=source, source_index=0, diagnostics=diagnostics)
        return LocalInput(
            label=source,
            kind="pkginfo",
            records=records,
            root_uids=[record.uid for record in records],
            metadata_present=True,
        )
    archive = inspect_archive(
        path,
        source=source,
        readelf=readelf,
        no_elf=no_elf,
        diagnostics=diagnostics,
    )
    if archive.failed:
        return LocalInput(label=source, kind="archive")
    if not archive.metadata_found:
        record = payload_only_record(source)
        _attach_payload([record], archive.payload_files, archive.elf, scanned=archive.elf_scanned)
        add_diagnostic(
            diagnostics,
            "payload_only",
            "archive has no usable .PKGINFO; declared dependency metadata is unavailable",
            source=source,
            severity="info",
        )
        return LocalInput(
            label=source,
            kind="archive",
            records=[record],
            root_uids=[record.uid],
            payload_only=True,
        )
    block = MetadataBlock(fields=archive.fields or {}, format="pkginfo")
    records = records_from_block(block, source=source, source_index=0, diagnostics=diagnostics)
    _attach_payload(records, archive.payload_files, archive.elf, scanned=archive.elf_scanned)
    return LocalInput(
        label=source,
        kind="archive",
        records=records,
        root_uids=[record.uid for record in records],
        metadata_present=True,
    )


@dataclass(frozen=True, slots=True)
class ArchitectureContext:
    """Repository and architecture context for one requiring package."""

    repository: str | None
    repo_architecture: str | None
    architecture: str | None
    elf_class: str | None
    unrestricted_architecture: bool = False


class Catalog:
    """Candidates bucketed by repository, repository architecture, and package architecture."""

    def __init__(self) -> None:
        self.records: list[PackageRecord] = []
        self.by_uid: dict[str, PackageRecord] = {}
        self.buckets: dict[tuple[str | None, str | None, str | None], list[PackageRecord]] = {}

    @staticmethod
    def key(record: PackageRecord) -> tuple[str | None, str | None, str | None]:
        """Return the candidate bucket key, keeping any and native packages separate."""
        return record.repository, record.repo_architecture, record.architecture

    def add(self, record: PackageRecord) -> PackageRecord:
        """Add a record once while retaining repeated relation fields within it."""
        existing = self.by_uid.get(record.uid)
        if existing is not None:
            return existing
        self.records.append(record)
        self.by_uid[record.uid] = record
        self.buckets.setdefault(self.key(record), []).append(record)
        return record

    def get(self, uid: str) -> PackageRecord | None:
        """Find a record by its stable report identifier."""
        return self.by_uid.get(uid)

    def context_records(self, context: ArchitectureContext) -> list[PackageRecord]:
        """Filter buckets by repository context before architecture matching."""
        result: list[PackageRecord] = []
        for (repository, repo_architecture, _), records in self.buckets.items():
            if context.repository is not None and repository != context.repository:
                continue
            if (
                context.repo_architecture is not None
                and repo_architecture != context.repo_architecture
            ):
                continue
            result.extend(records)
        return result


def _context_for(record: PackageRecord) -> ArchitectureContext:
    architecture = record.architecture
    unrestricted = architecture == "any" and record.repo_architecture is None
    if architecture == "any":
        # An any package has no native architecture restriction of its own.
        architecture = record.repo_architecture
    elf_class = record.unique_elf_class
    if elf_class is None and record.architecture == "i686":
        elf_class = "ELF32"
    return ArchitectureContext(
        record.repository,
        record.repo_architecture,
        architecture,
        elf_class,
        unrestricted,
    )


def architecture_status(  # noqa: C901, PLR0911, PLR0912
    candidate: PackageRecord, context: ArchitectureContext
) -> str:
    """Return yes, no, or unknown without guessing 32/64-bit or ISA identity."""
    if context.repository is not None and candidate.repository != context.repository:
        return "no"
    if (
        context.repo_architecture is not None
        and candidate.repo_architecture != context.repo_architecture
    ):
        return "no"
    candidate_architecture = candidate.architecture
    if candidate_architecture is None:
        return "unknown"
    if candidate_architecture == "any":
        if (
            context.elf_class
            and candidate.elf_classes
            and context.elf_class not in candidate.elf_classes
        ):
            return "no"
        return "yes"
    if context.elf_class and candidate.elf_classes:
        if context.elf_class not in candidate.elf_classes:
            return "no"
        if context.unrestricted_architecture:
            return "yes"
        if context.architecture is None:
            return "unknown"
        if candidate_architecture == context.architecture:
            return "yes"
        # ELF class proves width, not ISA. Only the x86 lib32/i686 pair can
        # legitimately cross package labels with matching 32-bit evidence.
        if context.elf_class == "ELF32" and {candidate_architecture, context.architecture} <= {
            "x86_64",
            "i686",
        }:
            return "yes"
        return "no"
    if context.unrestricted_architecture:
        return "yes"
    if context.architecture is None:
        return "unknown"
    if candidate_architecture != context.architecture:
        if (
            context.architecture == "i686"
            and candidate_architecture == "x86_64"
            and context.elf_class == "ELF32"
        ):
            return "unknown"
        return "no"
    if context.elf_class is None:
        return "yes"
    if candidate_architecture == "x86_64" and context.elf_class == "ELF32":
        return "unknown"
    architecture_class = {
        "i686": "ELF32",
        "x86_64": "ELF64",
        "aarch64": "ELF64",
    }.get(candidate_architecture)
    if architecture_class is not None:
        return "yes" if architecture_class == context.elf_class else "unknown"
    return "unknown"


def _deduplicate_matches(matches: list[CandidateMatch]) -> list[CandidateMatch]:
    """One package is one provider even if it repeats a provision field."""
    result: dict[str, CandidateMatch] = {}
    for match in matches:
        result.setdefault(match.record.uid, match)
    return list(result.values())


def _relation_matches(relation: Relation, version: str | None) -> bool:
    """Match a literal candidate version, treating missing versions as unknown."""
    if relation.operator is None:
        return True
    return version is not None and relation.matches_version(version)


def resolve_from_catalog(  # noqa: C901, PLR0911, PLR0912
    catalog: Catalog,
    requiring: PackageRecord,
    relation: Relation,
    kind: str,
) -> RequirementReport:
    """Resolve literal name/version first, then validated package provisions."""
    if relation.malformed:
        return RequirementReport(kind, relation, "malformed", reason="malformed relation")
    context = _context_for(requiring)
    records = catalog.context_records(context)
    named = [record for record in records if record.name == relation.name]
    named_status = {record.uid: architecture_status(record, context) for record in named}
    compatible_named = [record for record in named if named_status[record.uid] == "yes"]
    unknown_named = [record for record in named if named_status[record.uid] == "unknown"]
    blocked_named = [record for record in named if named_status[record.uid] == "no"]
    literal = [record for record in compatible_named if _relation_matches(relation, record.version)]
    selected = [CandidateMatch(record, "literal") for record in literal]
    literal_uids = {record.uid for record in literal}
    mismatched = [
        CandidateMatch(record, "literal_mismatch")
        for record in compatible_named
        if record.uid not in literal_uids
    ]
    unknown_named_matches = [
        CandidateMatch(record, "architecture_unknown") for record in unknown_named
    ]
    possible_unknown_named = [
        CandidateMatch(record, "architecture_unknown")
        for record in unknown_named
        if _relation_matches(relation, record.version)
    ]
    bare: list[CandidateMatch] = []
    unknown_providers: list[CandidateMatch] = []
    blocked_providers: list[CandidateMatch] = []
    if not selected:
        for record in records:
            status = architecture_status(record, context)
            for provision in record.provides:
                if provision.malformed or provision.name != relation.name:
                    continue
                match = CandidateMatch(record, "provision_mismatch", provision)
                if status == "no":
                    blocked_providers.append(match)
                    continue
                if status == "unknown":
                    if relation.operator is None or provision_satisfies(relation, provision):
                        unknown_providers.append(match)
                    continue
                if provision_satisfies(relation, provision):
                    match.via = "provides"
                    selected.append(match)
                elif relation.operator is not None and provision.operator is None:
                    bare.append(match)
                else:
                    mismatched.append(match)
    selected = _deduplicate_matches(selected)
    if len(selected) > 1:
        return RequirementReport(
            kind, relation, "ambiguous", selected, "multiple satisfying providers"
        )
    if len(selected) == 1:
        unknown_related = _deduplicate_matches(unknown_providers + possible_unknown_named)
        if unknown_related:
            return RequirementReport(
                kind,
                relation,
                "architecture_unknown",
                _deduplicate_matches(selected + unknown_related),
                "another possible provider has unknown architecture or ELF evidence",
            )
        return RequirementReport(kind, relation, "resolved", selected)
    if bare:
        return RequirementReport(
            kind,
            relation,
            "bare_only_provider",
            bare,
            "a versioned requirement cannot be satisfied by an unversioned provision",
        )
    if mismatched:
        return RequirementReport(
            kind,
            relation,
            "version_mismatch",
            _deduplicate_matches(mismatched),
            "literal version or equality provision does not satisfy the constraint",
        )
    unknown_related = _deduplicate_matches(unknown_providers + unknown_named_matches)
    if unknown_related:
        return RequirementReport(
            kind,
            relation,
            "architecture_unknown",
            unknown_related,
            "provider architecture cannot be established from metadata and ELF evidence",
        )
    if blocked_named or blocked_providers:
        related = blocked_providers + [
            CandidateMatch(record, "architecture_mismatch") for record in blocked_named
        ]
        return RequirementReport(
            kind,
            relation,
            "architecture_mismatch",
            _deduplicate_matches(related),
            "candidate architecture or ELF class does not match",
        )
    return RequirementReport(kind, relation, "missing", reason="no literal package or provider")


class Inspector:
    """Own the read-only local inspection state."""

    def __init__(
        self,
        *,
        transitive: bool = False,
        no_elf: bool = False,
        readelf: str = "readelf",
        max_transitive: int = 128,
        emit_diagnostics: bool = True,
    ) -> None:
        self.transitive_enabled = transitive
        self.no_elf = no_elf
        self.readelf = readelf
        self.max_transitive = max_transitive
        self.emit_diagnostics = emit_diagnostics
        self.catalog = Catalog()
        self.diagnostics: list[Diagnostic] = []
        self.inputs: list[LocalInput] = []
        self.root_uids: list[str] = []
        self.comparisons: list[JsonObject] = []
        self.transitive: JsonObject = {
            "enabled": transitive,
            "roots": [],
            "nodes": [],
            "edges": [],
        }

    def add(self, diagnostic: Diagnostic) -> None:
        """Retain a diagnostic and mirror it to stderr."""
        self.diagnostics.append(diagnostic)
        if self.emit_diagnostics:
            source = f" [{diagnostic.source}]" if diagnostic.source else ""
            sys.stderr.write(
                f"{PROG}: {diagnostic.severity}: {diagnostic.code}{source}: {diagnostic.message}\n"
            )

    def absorb(self, diagnostics: Sequence[Diagnostic]) -> None:
        """Emit diagnostics produced by standalone parser/adaptor functions."""
        for diagnostic in diagnostics:
            self.add(diagnostic)

    def run(self, inputs: Sequence[Path]) -> None:
        """Inspect local inputs without any network client."""
        for path in inputs:
            parser_diagnostics: list[Diagnostic] = []
            try:
                value = inspect_local_input(
                    path,
                    readelf=self.readelf,
                    no_elf=self.no_elf,
                    diagnostics=parser_diagnostics,
                )
            except OSError as error:
                self.add(Diagnostic("input_failed", str(error), source=str(path), fatal=True))
                continue
            self.absorb(parser_diagnostics)
            self.inputs.append(value)
            for record in value.records:
                self.catalog.add(record)
            self.root_uids.extend(value.root_uids)
        self.compare_local_metadata()
        for record in list(self.catalog.records):
            self.analyze_record(record)
        if self.transitive_enabled:
            self.build_transitive(self.root_uids)

    def compare_local_metadata(self) -> None:
        """Report local recipe/archive differences without claiming staleness."""
        groups: dict[tuple[str, str | None, str | None, str | None], list[PackageRecord]] = {}
        for record in self.catalog.records:
            if record.name:
                key = (
                    record.name,
                    record.repository,
                    record.repo_architecture,
                    record.architecture,
                )
                groups.setdefault(key, []).append(record)
        for records in groups.values():
            for left_index, left in enumerate(records):
                for right in records[left_index + 1 :]:
                    self.compare_records(left, right)

    def compare_records(self, left: PackageRecord, right: PackageRecord) -> None:
        """Compare two metadata views and label differences as review evidence."""
        if left.uid == right.uid or left.name != right.name:
            return
        differences: list[JsonObject] = []
        if left.version != right.version:
            differences.append({"field": "version", "left": left.version, "right": right.version})
        for category in RELATION_CATEGORIES:
            left_raw = [relation.raw for relation in left.dependencies[category]]
            right_raw = [relation.raw for relation in right.dependencies[category]]
            if left_raw != right_raw:
                differences.append({"field": category, "left": left_raw, "right": right_raw})
        left_provides = [relation.raw for relation in left.provides]
        right_provides = [relation.raw for relation in right.provides]
        if left_provides != right_provides:
            differences.append(
                {"field": "provides", "left": left_provides, "right": right_provides}
            )
        if not differences:
            return
        self.comparisons.append({"left": left.uid, "right": right.uid, "differences": differences})
        self.add(
            Diagnostic(
                "metadata_difference",
                f"{left.source} and {right.source} differ in "
                + ", ".join(str(item["field"]) for item in differences)
                + "; review the evidence, not proof of staleness",
                source=left.uid,
            )
        )

    def analyze_record(self, record: PackageRecord) -> None:
        """Analyze declared fields once; never recursively walk non-runtime deps."""
        if record.requirements_analyzed or not record.name:
            return
        record.requirements_analyzed = True
        for category in RELATION_CATEGORIES:
            for relation in record.dependencies[category]:
                report = resolve_from_catalog(self.catalog, record, relation, category)
                record.requirements.append(report)
                self.report_resolution(record, report)

    def report_resolution(self, record: PackageRecord, report: RequirementReport) -> None:
        """Turn unresolved states into visible diagnostics, not false proof."""
        if report.status == "resolved":
            return
        messages = {
            "missing": "no literal package or provider",
            "ambiguous": "ambiguous satisfying providers",
            "version_mismatch": "version mismatch",
            "bare_only_provider": "bare-only provider for a versioned requirement",
            "architecture_unknown": "unknown provider architecture",
            "architecture_mismatch": "architecture mismatch",
            "malformed": "malformed relation",
        }
        summary = messages.get(report.status, report.status)
        prefix = f"{record.name or record.source}: {report.kind} {report.relation.raw!r}: "
        message = f"{prefix}{summary}"
        if report.reason and report.reason != summary:
            message += f" ({report.reason})"
        severity = (
            "warning" if report.status in {"ambiguous", "architecture_unknown"} else "finding"
        )
        self.add(
            Diagnostic(
                f"dependency_{report.status}",
                message,
                source=record.uid,
                severity=severity,
            )
        )

    def build_transitive(self, roots: list[str]) -> None:
        """Walk only resolved runtime edges, retaining direct resolution findings."""
        self.transitive["roots"] = list(roots)
        queue = deque(dict.fromkeys(roots))
        queued = set(queue)
        visited: set[str] = set()
        nodes: list[str] = []
        edges: list[JsonObject] = []
        while queue and len(nodes) < self.max_transitive:
            uid = queue.popleft()
            if uid in visited:
                continue
            record = self.catalog.get(uid)
            if record is None:
                continue
            visited.add(uid)
            nodes.append(uid)
            self.analyze_record(record)
            for requirement in record.requirements:
                if requirement.kind != "runtime" or requirement.status != "resolved":
                    continue
                if len(requirement.candidates) != 1:
                    continue
                target = requirement.candidates[0].record
                edges.append(
                    {
                        "from": record.uid,
                        "to": target.uid,
                        "relation": requirement.relation.raw,
                        "via": requirement.candidates[0].via,
                    }
                )
                if target.uid not in visited and target.uid not in queued:
                    queued.add(target.uid)
                    queue.append(target.uid)
        if queue:
            self.add(
                Diagnostic(
                    "transitive_limit",
                    f"runtime traversal stopped at {self.max_transitive} packages",
                    severity="warning",
                )
            )
        self.transitive["nodes"] = nodes
        self.transitive["edges"] = edges

    def as_dict(self) -> JsonObject:
        """Return the complete stable JSON report."""
        return {
            "schema_version": 1,
            "mode": "local",
            "evidence_note": EVIDENCE_NOTE,
            "inputs": [input_value.as_dict() for input_value in self.inputs],
            "packages": [record.as_dict() for record in self.catalog.records],
            "comparisons": self.comparisons,
            "diagnostics": [diagnostic.as_dict() for diagnostic in self.diagnostics],
            "transitive": self.transitive,
        }


@dataclass(frozen=True, slots=True)
class Options:
    """Validated command-line options."""

    inputs: tuple[Path, ...]
    json_output: bool
    transitive: bool
    no_elf: bool
    readelf: str
    max_transitive: int


def argument_failure(message: str, *, cause: ValueError | None = None) -> NoReturn:
    """Raise an argparse type error while retaining its cause."""
    error = argparse.ArgumentTypeError(message)
    if cause is None:
        raise error
    raise error from cause


def _positive_int(value: str) -> int:
    try:
        result = int(value)
    except ValueError as error:
        argument_failure("expected an integer", cause=error)
    if result < 1:
        argument_failure("expected a positive integer")
    return result


def parse_args(argv: Sequence[str]) -> Options:
    """Parse local-only options; no package name can trigger a network request."""
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=__doc__.split("\n", 1)[0],
        epilog=(
            "INPUT may be a recipe directory, .SRCINFO, .PKGINFO, package archive, "
            "extracted package root, or payload-only tree. Download packages separately."
        ),
        allow_abbrev=False,
    )
    parser.add_argument("inputs", nargs="+", type=Path, metavar="INPUT")
    parser.add_argument("--json", dest="json_output", action="store_true", help="emit stable JSON")
    parser.add_argument(
        "--transitive", action="store_true", help="walk resolved runtime depends only"
    )
    parser.add_argument("--readelf", default="readelf", help="ELF inspection tool")
    parser.add_argument("--no-elf", action="store_true", help="do not inspect ELF payload contents")
    parser.add_argument("--max-transitive", type=_positive_int, default=128)
    args = parser.parse_args(argv)
    return Options(
        inputs=tuple(args.inputs),
        json_output=args.json_output,
        transitive=args.transitive,
        no_elf=args.no_elf,
        readelf=args.readelf,
        max_transitive=args.max_transitive,
    )


def emit(line: str) -> None:
    """Write one human-report line to stdout."""
    sys.stdout.write(f"{line}\n")


def _print_record(record: PackageRecord) -> None:
    identity = record.name or "<payload-only>"
    version = record.version or "<unknown-version>"
    architecture = record.architecture or "<unknown-arch>"
    emit(f"{identity} {version} [{architecture}] ({record.metadata_format or 'no metadata'})")
    if record.payload_only or not record.metadata_present:
        emit("  declared metadata: unavailable (payload-only input)")
    for category in RELATION_CATEGORIES:
        relations = record.dependencies[category]
        if relations:
            raw = ", ".join(relation.raw for relation in relations)
            emit(f"  {category}: {raw}")
    if record.provides:
        emit("  provides: " + ", ".join(relation.raw for relation in record.provides))
    for requirement in record.requirements:
        candidates = ", ".join(
            f"{candidate.record.name or candidate.record.uid} ({candidate.via})"
            for candidate in requirement.candidates
        )
        suffix = f" -> {candidates}" if candidates else ""
        emit(f"    {requirement.kind} {requirement.relation.raw!r}: {requirement.status}{suffix}")
    if record.elf_scanned:
        for item in record.elf:
            emit(
                f"  ELF {item.path}: {item.elf_class or 'unknown-class'}; "
                f"SONAME={item.soname}; NEEDED={item.needed}; "
                f"dynamic_section={item.dynamic_section}"
            )
            if item.error:
                emit(f"    readelf: {item.error}")


def print_human(inspector: Inspector) -> None:
    """Write the human report to stdout; diagnostics remain on stderr."""
    for value in inspector.inputs:
        emit(f"Input {value.label} [{value.kind}]")
        if not value.records:
            emit("  no package records")
        for record in value.records:
            _print_record(record)
    if inspector.transitive_enabled:
        emit("Transitive runtime report:")
        emit(f"  roots: {inspector.transitive['roots']}")
        emit(f"  nodes: {inspector.transitive['nodes']}")
        for edge in inspector.transitive["edges"]:
            emit(f"  {edge['from']} --{edge['relation']}--> {edge['to']} ({edge['via']})")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the local inspector and return a process exit status."""
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        options = parse_args(arguments)
    except SystemExit as error:
        return int(error.code or 0)
    inspector = Inspector(
        transitive=options.transitive,
        no_elf=options.no_elf,
        readelf=options.readelf,
        max_transitive=options.max_transitive,
    )
    try:
        inspector.run(options.inputs)
    except KeyboardInterrupt:
        return 130
    except OSError as error:
        inspector.add(Diagnostic("inspection_failed", str(error), fatal=True))
    if options.json_output:
        sys.stdout.write(json.dumps(inspector.as_dict(), indent=2, sort_keys=True) + "\n")
    else:
        print_human(inspector)
    return 1 if any(diagnostic.fatal for diagnostic in inspector.diagnostics) else 0


if __name__ == "__main__":
    raise SystemExit(main())
