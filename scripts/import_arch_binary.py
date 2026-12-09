#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Import a pinned Arch binary package set into an existing Devario repository.

This replaces the four near-duplicate ``import-arch-*.fish`` scripts with one
code path and a :data:`PROFILES` table. Run it as the repository/signing-key
owner with Remora's worker stopped. ``GNUPGHOME`` may point at the existing
repository signing keyring. Set ``SKIP_ARCH_SIGNATURE=1`` to bypass Arch
signature verification; Devario signing still runs.

Usage::

    python3 scripts/import_arch_binary.py PACKAGE DB_PATH KEY_FINGERPRINT

The tool downloads the pinned archives into ``$XDG_CACHE_HOME`` (or
``~/.cache``) under ``devario-arch-stopgap``, checks each archive's package
name, version, and architecture, and prints its declared dependencies for
review. It then stages a copy of the repository database pair, re-signs the
unchanged archives with the Devario key, updates the database with
``shelly repo-db add``, verifies the staged artifacts, and publishes them with
individual renames. Remora's SQLite state, build status, and mirror sync are
managed separately by the database administrator.

The script uses only the standard library and runs on the host interpreter;
it deliberately has no PEP 723 header because the Remora host may have no uv.
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from collections.abc import Sequence

PROG = "import_arch_binary.py"
ARCH_KEYRING = Path("/usr/share/pacman/keyrings/archlinux.gpg")
CACHE_DIRECTORY = "devario-arch-stopgap"
ARCHIVE_SUFFIX = "x86_64.pkg.tar.zst"
COMPARE_CHUNK = 1 << 20

DB_PATTERN_LIBS = re.compile(r"devario-libs\.db\.tar\.(?:gz|xz|zst)")
DB_PATTERN_ANY = re.compile(r"devario-[a-z0-9-]+\.db\.tar\.(?:gz|xz|zst)")


@dataclass(frozen=True, slots=True)
class Profile:
    """One pinned Arch package set and the text that describes it."""

    name: str
    label: str
    version: str
    packages: tuple[str, ...]
    db_pattern: re.Pattern[str]
    db_hint: str
    download_size: str
    closing_notes: tuple[str, ...]
    verify_devario_signatures: bool = True
    require_files_archive: bool = False

    def archive_name(self, package: str) -> str:
        """Return the archived file name for one package of this profile."""
        return f"{package}-{self.version}-{ARCHIVE_SUFFIX}"

    @property
    def archive_names(self) -> tuple[str, ...]:
        """Return every archived file name in profile order."""
        return tuple(self.archive_name(package) for package in self.packages)

    def download_message(self) -> str:
        """Return the line printed before the first download."""
        if len(self.packages) == 1:
            archive = self.archive_name(self.packages[0])
            return (
                f"Downloading {archive} (about {self.download_size}; "
                "interrupted downloads can resume)..."
            )
        return (
            f"Downloading {len(self.packages)} {self.label} packages "
            f"(about {self.download_size} total; interrupted downloads can resume)."
        )

    def success_message(self, database: Path) -> str:
        """Return the line printed after all artifacts are published."""
        if len(self.packages) == 1:
            return f"Added {self.archive_name(self.packages[0])} to {database}"
        return f"Added all {len(self.packages)} {self.label} {self.version} packages to {database}"


DB_ADMIN_NOTE = (
    "Have the DB admin update Remora status, then restart remora.service "
    "and request the normal mirror sync."
)

PROFILES: dict[str, Profile] = {
    "hipblaslt": Profile(
        name="hipblaslt",
        label="hipBLASLt",
        version="7.2.4-1",
        packages=("hipblaslt",),
        db_pattern=DB_PATTERN_LIBS,
        db_hint="Use the existing devario-libs.db.tar.gz/xz/zst database.",
        download_size="1.6 GB",
        closing_notes=(
            "Restart the Remora worker and request the normal mirror sync if applicable.",
            (
                "This imports the Arch binary as-is; it does not use the custom GPU target list "
                "or disable rocRoller."
            ),
        ),
        verify_devario_signatures=False,
    ),
    "migraphx": Profile(
        name="migraphx",
        label="MIGraphX",
        version="7.2.3-7",
        packages=("migraphx",),
        db_pattern=DB_PATTERN_LIBS,
        db_hint="Use the existing devario-libs.db.tar.gz/xz/zst database.",
        download_size="66 MB",
        closing_notes=(
            DB_ADMIN_NOTE,
            "This imports the Arch binary unchanged; it does not rebuild MIGraphX or rocMLIR.",
        ),
    ),
    "miopen-hip": Profile(
        name="miopen-hip",
        label="MIOpen",
        version="7.2.4-1",
        packages=("miopen-hip",),
        db_pattern=DB_PATTERN_LIBS,
        db_hint="Use the existing devario-libs.db.tar.gz/xz/zst database.",
        download_size="291 MB",
        closing_notes=(
            DB_ADMIN_NOTE,
            "This imports the Arch binary unchanged; it does not rebuild MIOpen or rocMLIR.",
        ),
    ),
    "onnxruntime": Profile(
        name="onnxruntime",
        label="ONNX Runtime",
        version="1.29.0-3",
        packages=(
            "onnxruntime-cpu",
            "onnxruntime-cuda",
            "onnxruntime-rocm",
            "python-onnxruntime-cpu",
            "python-onnxruntime-cuda",
            "python-onnxruntime-rocm",
        ),
        db_pattern=DB_PATTERN_ANY,
        db_hint="Use an existing devario-*.db.tar.gz/xz/zst database.",
        download_size="905 MB",
        closing_notes=(
            DB_ADMIN_NOTE,
            (
                "Arch CPU flags, GPU targets and package metadata are unchanged; custom "
                "v3/four-target settings require a native rebuild."
            ),
            "Existing opt entries are preserved; review their migration separately.",
        ),
        require_files_archive=True,
    ),
}


class ImportToolError(Exception):
    """A condition the operator must correct before the import can continue."""


def fail(message: str) -> NoReturn:
    """Abort the import with an operational error."""
    raise ImportToolError(message)


def say(message: str) -> None:
    """Write a progress or result line to stdout."""
    sys.stdout.write(f"{message}\n")


def executable(tool: str) -> str:
    """Return the absolute path of a required command or stop the run."""
    path = shutil.which(tool)
    if path is None:
        fail(f"Missing required command: {tool}")
    return path


def execute(
    command: Sequence[str],
    *,
    stdout: int | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command without a shell, resolving its executable through PATH."""
    resolved = [executable(command[0]), *command[1:]]
    # The executable is an absolute path and no shell is involved.
    return subprocess.run(resolved, check=False, text=True, stdout=stdout)  # noqa: S603


def require_commands(names: Sequence[str]) -> None:
    """Check the tools used by every step before any download starts."""
    for name in names:
        executable(name)


def resolve_database(argument: str) -> Path:
    """Return the existing repository database path, symlinks resolved."""
    try:
        return Path(argument).resolve(strict=True)
    except OSError, RuntimeError:
        fail("Repository database does not exist.")


def download_cache() -> Path:
    """Return the shared resumable download cache."""
    root = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
    return Path(root) / CACHE_DIRECTORY


def files_equal(left: Path, right: Path) -> bool:
    """Compare two files in chunks so a 1.6 GB archive stays off the heap."""
    try:
        if left.stat().st_size != right.stat().st_size:
            return False
        with left.open("rb") as first, right.open("rb") as second:
            while chunk := first.read(COMPARE_CHUNK):
                if chunk != second.read(COMPARE_CHUNK):
                    return False
    except OSError:
        return False
    return True


def require_secret_key(fingerprint: str) -> None:
    """Require the Devario signing key in the active GnuPG home."""
    result = execute(
        ["gpg", "--batch", "--list-secret-keys", "--", fingerprint],
        stdout=subprocess.DEVNULL,
    )
    if result.returncode != 0:
        fail("Repository signing key is unavailable; check the account and GNUPGHOME.")


def require_worker_stopped() -> None:
    """Refuse to publish while Remora's worker is active."""
    result = execute(
        ["systemctl", "show", "--property=ActiveState", "--value", "remora.service"],
        stdout=subprocess.PIPE,
    )
    if result.returncode != 0:
        fail("Cannot check remora.service; run this on the Remora host.")
    state = result.stdout.strip()
    if state not in {"inactive", "failed"}:
        fail(f"Stop remora.service before importing (state: {state}).")


def curl(url: str, output: Path, *, resume: bool) -> int:
    """Download one file, optionally resuming a partial one."""
    command = ["curl", "--fail", "--location", "--retry", "3"]
    if resume:
        command.extend(("--continue-at", "-"))
    command.extend(("--output", str(output), url))
    return execute(command).returncode


def download_archives(profile: Profile, cache: Path, *, verify_arch: bool) -> list[Path]:
    """Download every pinned archive and its optional Arch signature."""
    say(profile.download_message())
    if not verify_arch:
        say("Skipping Arch signature verification (SKIP_ARCH_SIGNATURE=1).")
    archives: list[Path] = []
    for package in profile.packages:
        filename = profile.archive_name(package)
        url = f"https://archive.archlinux.org/packages/{package[0]}/{package}/{filename}"
        target = cache / filename
        if curl(url, target, resume=True) != 0:
            fail(f"Download failed for {package}; rerun to resume.")
        if verify_arch:
            signature = cache / f"{filename}.arch.sig"
            if curl(f"{url}.sig", signature, resume=False) != 0:
                fail(f"Signature download failed: {package}")
            result = execute(["gpgv", "--keyring", str(ARCH_KEYRING), str(signature), str(target)])
            if result.returncode != 0:
                fail(f"Arch signature verification failed: {package}")
        archives.append(target)
    return archives


def read_metadata(archive: Path, package: str) -> list[str]:
    """Return the ``.PKGINFO`` lines of one archive."""
    result = execute(["bsdtar", "-xOf", str(archive), ".PKGINFO"], stdout=subprocess.PIPE)
    if result.returncode != 0:
        fail(f"Cannot read package metadata: {package}")
    return result.stdout.splitlines()


def check_metadata(profile: Profile, package: str, lines: Sequence[str]) -> None:
    """Require the pinned package name, version, and architecture."""
    if f"pkgname = {package}" not in lines:
        fail(f"Unexpected package name: {package}")
    if f"pkgver = {profile.version}" not in lines:
        fail(f"Unexpected package version: {package}")
    if "arch = x86_64" not in lines:
        fail(f"Unexpected package architecture: {package}")


def check_existing_archive(archive: Path, repo_dir: Path) -> None:
    """Allow a repeated import only when the archive is byte-identical."""
    existing = repo_dir / archive.name
    if existing.is_file() and not files_equal(archive, existing):
        fail(f"A different archive with the same filename already exists: {archive.name}")


def print_dependencies(profile: Profile, package: str, lines: Sequence[str]) -> None:
    """Print the dependencies the repository must already satisfy."""
    if len(profile.packages) == 1:
        say("Dependencies (must be satisfied by the repository):")
    else:
        say(f"{package} dependencies (must already be available to clients):")
    for line in lines:
        if line.startswith("depend = "):
            say(line)


def create_stage(profile: Profile, repo_dir: Path) -> Path:
    """Create a staging directory inside the repository for same-filesystem renames."""
    try:
        return Path(tempfile.mkdtemp(prefix=f".{profile.name}-import.", dir=repo_dir))
    except OSError:
        fail("Cannot create staging directory.")


def copy_database(
    stage: Path,
    repo_dir: Path,
    database_name: str,
    files_name: str,
) -> None:
    """Copy the existing database pair so other entries are preserved."""
    for name in (database_name, files_name):
        source = repo_dir / name
        if not source.is_file():
            continue
        try:
            shutil.copyfile(source, stage / name)
        except OSError:
            fail("Cannot stage repository metadata.")


def sign_packages(
    stage: Path,
    archives: Sequence[Path],
    fingerprint: str,
) -> None:
    """Stage each archive, make it readable, and attach a Devario signature."""
    for archive in archives:
        destination = stage / archive.name
        try:
            shutil.copyfile(archive, destination)
            destination.chmod(0o644)
        except OSError:
            fail(f"Cannot stage package: {archive.name}")
        result = execute(
            [
                "gpg",
                "--detach-sign",
                "--local-user",
                fingerprint,
                "--output",
                f"{destination}.sig",
                str(destination),
            ]
        )
        if result.returncode != 0:
            fail(f"Package signing failed: {archive.name}")


def update_database(
    stage: Path,
    database: Path,
    archives: Sequence[Path],
    fingerprint: str,
) -> None:
    """Re-sign the database pair and add every staged archive to it."""
    command = [
        "shelly",
        "repo-db",
        "add",
        "--sign",
        "--key",
        fingerprint,
        str(stage / database.name),
        *(str(stage / archive.name) for archive in archives),
    ]
    if execute(command).returncode != 0:
        fail("Repository update failed.")


def make_readable(stage: Path, names: Sequence[str]) -> None:
    """Require every staged artifact and make it world-readable."""
    for name in names:
        path = stage / name
        if not path.is_file():
            fail(f"Missing staged artifact: {name}")
        try:
            path.chmod(0o644)
        except OSError:
            fail(f"Cannot make staged artifact readable: {name}")


def verify_signatures(stage: Path, names: Sequence[str]) -> None:
    """Verify the Devario signatures before publication."""
    for name in names:
        result = execute(
            [
                "gpg",
                "--batch",
                "--verify",
                f"{stage / name}.sig",
                str(stage / name),
            ]
        )
        if result.returncode != 0:
            fail(f"Devario signature verification failed: {name}")


def publish(stage: Path, repo_dir: Path, names: Sequence[str]) -> None:
    """Move staged artifacts into place, retaining the stage on partial failure."""
    for name in names:
        try:
            (stage / name).replace(repo_dir / name)
        except OSError:
            fail(f"Publication failed at {name}; recovery files remain in {stage}.")


@dataclass(frozen=True, slots=True)
class Target:
    """The resolved repository database pair for one import."""

    database: Path
    db_name: str
    files_name: str

    @property
    def repo_dir(self) -> Path:
        """Return the directory that holds the database pair and archives."""
        return self.database.parent


def prepare(
    profile: Profile,
    database_argument: str,
    fingerprint: str,
    *,
    verify_arch: bool,
) -> Target:
    """Validate the host, database, worker, and signing key before downloading."""
    required = ["curl", "gpg", "bsdtar", "shelly", "systemctl"]
    if verify_arch:
        required.append("gpgv")
    require_commands(required)
    if verify_arch and not os.access(ARCH_KEYRING, os.R_OK):
        fail("Install/update archlinux-keyring first.")

    database = resolve_database(database_argument)
    if not profile.db_pattern.fullmatch(database.name):
        fail(profile.db_hint)
    if not os.access(database.parent, os.W_OK):
        fail("Run as an account with write access to the binary repository.")
    files_name = database.name.replace(".db.tar.", ".files.tar.", 1)
    if profile.require_files_archive and not (database.parent / files_name).is_file():
        fail("The matching repository .files archive is missing.")
    require_worker_stopped()
    require_secret_key(fingerprint)
    return Target(database, database.name, files_name)


def review_archives(profile: Profile, target: Target, archives: Sequence[Path]) -> None:
    """Check downloaded metadata and conflicts, then print the dependencies."""
    for package, archive in zip(profile.packages, archives, strict=True):
        lines = read_metadata(archive, package)
        check_metadata(profile, package, lines)
        check_existing_archive(archive, target.repo_dir)
        print_dependencies(profile, package, lines)


def staged_names(target: Target, archives: Sequence[Path]) -> list[str]:
    """Return every staged artifact in publication order."""
    return [
        *(archive.name for archive in archives),
        *(f"{archive.name}.sig" for archive in archives),
        target.db_name,
        f"{target.db_name}.sig",
        target.files_name,
        f"{target.files_name}.sig",
    ]


def publish_stage(
    profile: Profile,
    target: Target,
    archives: Sequence[Path],
    fingerprint: str,
) -> None:
    """Stage, sign, verify, and publish, retaining the stage on partial failure."""
    stage = create_stage(profile, target.repo_dir)
    names = staged_names(target, archives)
    try:
        copy_database(stage, target.repo_dir, target.db_name, target.files_name)
        sign_packages(stage, archives, fingerprint)
        update_database(stage, target.database, archives, fingerprint)
        make_readable(stage, names)
        if profile.verify_devario_signatures:
            verify_signatures(stage, (*profile.archive_names, target.db_name, target.files_name))
        require_worker_stopped()
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    # Publication uses individual renames; a partial failure retains the stage.
    publish(stage, target.repo_dir, names)
    shutil.rmtree(stage, ignore_errors=True)
    say(profile.success_message(target.database))
    for note in profile.closing_notes:
        say(note)


def import_package(profile: Profile, database_argument: str, fingerprint: str) -> None:
    """Run the complete download, sign, verify, and publish sequence."""
    verify_arch = os.environ.get("SKIP_ARCH_SIGNATURE") != "1"
    target = prepare(profile, database_argument, fingerprint, verify_arch=verify_arch)
    cache = download_cache()
    try:
        cache.mkdir(parents=True, exist_ok=True)
    except OSError:
        fail("Cannot create download cache.")
    archives = download_archives(profile, cache, verify_arch=verify_arch)
    review_archives(profile, target, archives)
    publish_stage(profile, target, archives, fingerprint)


def parse_args(argv: Sequence[str]) -> tuple[Profile, str, str]:
    """Parse the package profile, database path, and fingerprint."""
    parser = argparse.ArgumentParser(
        prog=PROG,
        description="Import a pinned Arch binary package set into a Devario repository.",
    )
    parser.add_argument(
        "package",
        choices=sorted(PROFILES),
        metavar="PACKAGE",
        help="pinned package set to import (%(choices)s)",
    )
    parser.add_argument("database", help="existing .db.tar.gz/xz/zst path")
    parser.add_argument("fingerprint", help="Devario repository signing key fingerprint")
    options = parser.parse_args(argv)
    return PROFILES[options.package], options.database, options.fingerprint


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit status."""
    arguments = sys.argv[1:] if argv is None else list(argv)
    profile, database, fingerprint = parse_args(arguments)
    try:
        import_package(profile, database, fingerprint)
    except ImportToolError as error:
        sys.stderr.write(f"Error: {error}\n")
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
