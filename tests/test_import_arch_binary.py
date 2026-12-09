# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard scripts/import_arch_binary.py's profiles, staging, and CLI."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Sequence

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "import_arch_binary.py"
FINGERPRINT = "BB62CD2725FD8E25558F900A84F94F672976872C"


def load_module() -> Any:
    """Import the script by path; scripts/ is not a package."""
    spec = importlib.util.spec_from_file_location("import_arch_binary", SCRIPT)
    if spec is None or spec.loader is None:
        msg = f"cannot load {SCRIPT}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


tool = load_module()


def metadata_for(profile: Any) -> dict[str, str]:
    """Return the fake .PKGINFO text for every archive of a profile."""
    return {
        profile.archive_name(package): (
            f"pkgname = {package}\npkgver = {profile.version}\narch = x86_64\ndepend = glibc\n"
        )
        for package in profile.packages
    }


def make_repository(directory: Path, name: str = "devario-libs") -> Path:
    """Create a repository directory with the database pair and return the database."""
    directory.mkdir(parents=True)
    database = directory / f"{name}.db.tar.gz"
    database.write_bytes(b"database")
    (directory / f"{name}.files.tar.gz").write_bytes(b"files")
    return database


class FakeExec:
    """Stand in for execute(): record commands and perform their file effects."""

    def __init__(self, metadata: dict[str, str]) -> None:
        self.metadata = metadata
        self.commands: list[list[str]] = []
        self.worker_status = 0
        self.worker_state = "inactive"
        self.sign_status = 0
        self.arch_verify_status = 0
        self.devario_verify_status = 0

    def __call__(
        self,
        command: Sequence[str],
        *,
        stdout: int | None = None,
    ) -> subprocess.CompletedProcess[str]:
        del stdout  # the fake always returns its output
        args = list(command)
        self.commands.append(args)
        match args[0]:
            case "curl":
                return self._curl(args)
            case "gpg":
                return self._gpg(args)
            case "gpgv":
                return self._done(args, self.arch_verify_status)
            case "bsdtar":
                return self._bsdtar(args)
            case "systemctl":
                return self._done(args, self.worker_status, f"{self.worker_state}\n")
            case "shelly":
                return self._shelly(args)
            case unknown:
                msg = f"unexpected command: {unknown}"
                raise AssertionError(msg)

    @staticmethod
    def _done(
        args: Sequence[str],
        code: int,
        output: str = "",
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(args, code, output, None)

    def _curl(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        output = Path(args[args.index("--output") + 1])
        if output.name.endswith(".arch.sig"):
            output.write_bytes(b"arch-signature")
        else:
            output.write_bytes(self.metadata[output.name].encode())
        return self._done(args, 0)

    def _gpg(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        if "--list-secret-keys" in args:
            return self._done(args, 0)
        if "--detach-sign" in args:
            output = Path(args[args.index("--output") + 1])
            if self.sign_status == 0:
                output.write_bytes(b"devario-signature")
            return self._done(args, self.sign_status)
        if "--verify" in args:
            return self._done(args, self.devario_verify_status)
        msg = f"unexpected gpg command: {args}"
        raise AssertionError(msg)

    def _bsdtar(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        archive = Path(args[2])
        return self._done(args, 0, self.metadata[archive.name])

    def _shelly(self, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
        database = Path(args[6])
        files = database.parent / database.name.replace(".db.tar.", ".files.tar.", 1)
        for artifact in (database, files):
            artifact.with_name(f"{artifact.name}.sig").write_bytes(b"devario-signature")
        return self._done(args, 0)


def install(monkeypatch: pytest.MonkeyPatch, fake: FakeExec) -> None:
    """Wire the fake command runner into the module."""
    monkeypatch.setattr(tool, "executable", lambda name: name)
    monkeypatch.setattr(tool, "execute", fake)


def trust_arch_keyring(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Point Arch verification at a readable keyring file."""
    keyring = tmp_path / "archlinux.gpg"
    keyring.write_bytes(b"keyring")
    monkeypatch.setattr(tool, "ARCH_KEYRING", keyring)


def run_cli(*args: str) -> tuple[int, str, str]:
    """Call main() in-process and capture both streams and the exit status."""
    stdout, stderr = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = tool.main(list(args))
    return code, stdout.getvalue(), stderr.getvalue()


def test_profiles_cover_the_four_pinned_package_sets() -> None:
    assert set(tool.PROFILES) == {"hipblaslt", "migraphx", "miopen-hip", "onnxruntime"}
    assert tool.PROFILES["hipblaslt"].version == "7.2.4-1"
    assert tool.PROFILES["migraphx"].version == "7.2.3-7"
    assert tool.PROFILES["miopen-hip"].version == "7.2.4-1"
    onnxruntime = tool.PROFILES["onnxruntime"]
    assert onnxruntime.version == "1.29.0-3"
    assert len(onnxruntime.packages) == 6
    assert onnxruntime.require_files_archive
    assert not tool.PROFILES["hipblaslt"].verify_devario_signatures
    assert tool.PROFILES["migraphx"].verify_devario_signatures


@pytest.mark.parametrize(
    ("profile", "database", "accepted"),
    [
        ("hipblaslt", "devario-libs.db.tar.gz", True),
        ("hipblaslt", "devario-libs.db.tar.xz", True),
        ("hipblaslt", "devario-libs.db.tar.zst", True),
        ("hipblaslt", "devario-development.db.tar.gz", False),
        ("hipblaslt", "devario-libs.tar.gz", False),
        ("migraphx", "devario-development.db.tar.gz", False),
        ("miopen-hip", "devario-libs.files.tar.gz", False),
        ("onnxruntime", "devario-development.db.tar.gz", True),
        ("onnxruntime", "devario-libs.db.tar.zst", True),
        ("onnxruntime", "devario-.db.tar.gz", False),
        ("onnxruntime", "Devario-libs.db.tar.gz", False),
    ],
)
def test_database_patterns_scope_each_profile(
    profile: str,
    database: str,
    *,
    accepted: bool,
) -> None:
    pattern = tool.PROFILES[profile].db_pattern
    assert bool(pattern.fullmatch(database)) is accepted


def test_archive_names_use_the_pinned_version() -> None:
    profile = tool.PROFILES["miopen-hip"]
    assert profile.archive_name("miopen-hip") == "miopen-hip-7.2.4-1-x86_64.pkg.tar.zst"


def test_missing_database_is_reported(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("SKIP_ARCH_SIGNATURE", "1")
    install(monkeypatch, FakeExec({}))
    code, _, stderr = run_cli("migraphx", str(tmp_path / "missing.db.tar.gz"), FINGERPRINT)
    assert code == 1
    assert stderr == "Error: Repository database does not exist.\n"


def test_database_for_another_repository_is_rejected(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("SKIP_ARCH_SIGNATURE", "1")
    install(monkeypatch, FakeExec({}))
    database = make_repository(tmp_path / "repo", "devario-development")
    code, _, stderr = run_cli("hipblaslt", str(database), FINGERPRINT)
    assert code == 1
    assert stderr == ("Error: Use the existing devario-libs.db.tar.gz/xz/zst database.\n")


def test_active_worker_stops_before_any_download(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("SKIP_ARCH_SIGNATURE", "1")
    database = make_repository(tmp_path / "repo")
    fake = FakeExec(metadata_for(tool.PROFILES["migraphx"]))
    fake.worker_state = "active"
    install(monkeypatch, fake)
    code, _, stderr = run_cli("migraphx", str(database), FINGERPRINT)
    assert code == 1
    assert stderr == "Error: Stop remora.service before importing (state: active).\n"
    assert not [command for command in fake.commands if command[0] == "curl"]


def test_import_signs_verifies_and_publishes(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["migraphx"]
    database = make_repository(tmp_path / "repo")
    fake = FakeExec(metadata_for(profile))
    install(monkeypatch, fake)

    code, stdout, stderr = run_cli("migraphx", str(database), FINGERPRINT)

    assert (code, stderr) == (0, "")
    archive = database.parent / profile.archive_name("migraphx")
    assert archive.is_file()
    assert archive.with_name(f"{archive.name}.sig").is_file()
    assert database.with_name(f"{database.name}.sig").is_file()
    assert database.with_name("devario-libs.files.tar.gz.sig").is_file()
    assert not list(database.parent.glob(".migraphx-import.*"))
    cached = tmp_path / "cache-home" / "devario-arch-stopgap" / archive.name
    assert cached.is_file()
    assert f"Added {archive.name} to {database}" in stdout
    assert "depend = glibc" in stdout

    curls = [command[-1] for command in fake.commands if command[0] == "curl"]
    url = f"https://archive.archlinux.org/packages/m/migraphx/{archive.name}"
    assert curls == [url, f"{url}.sig"]
    signed = [command for command in fake.commands if "--detach-sign" in command]
    assert [Path(command[-1]).name for command in signed] == [archive.name]
    shelly = next(command for command in fake.commands if command[0] == "shelly")
    assert shelly[1:6] == ["repo-db", "add", "--sign", "--key", FINGERPRINT]
    assert [Path(path).name for path in shelly[6:]] == [database.name, archive.name]
    verified = [
        Path(command[-1]).name
        for command in fake.commands
        if command[0] == "gpg" and "--verify" in command
    ]
    assert verified == [archive.name, database.name, "devario-libs.files.tar.gz"]


def test_skip_arch_signature_skips_arch_verification_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("SKIP_ARCH_SIGNATURE", "1")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    profile = tool.PROFILES["hipblaslt"]
    database = make_repository(tmp_path / "repo")
    fake = FakeExec(metadata_for(profile))
    install(monkeypatch, fake)

    code, stdout, stderr = run_cli("hipblaslt", str(database), FINGERPRINT)

    assert (code, stderr) == (0, "")
    assert "Skipping Arch signature verification (SKIP_ARCH_SIGNATURE=1)." in stdout
    assert not [command for command in fake.commands if command[0] == "gpgv"]
    cache = tmp_path / "cache-home" / "devario-arch-stopgap"
    assert not (cache / f"{profile.archive_name('hipblaslt')}.arch.sig").exists()
    assert not [
        command for command in fake.commands if command[0] == "gpg" and "--verify" in command
    ]


def test_existing_archive_must_be_byte_identical(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["migraphx"]
    database = make_repository(tmp_path / "repo")
    archive = database.parent / profile.archive_name("migraphx")
    archive.write_bytes(b"different")
    fake = FakeExec(metadata_for(profile))
    install(monkeypatch, fake)

    code, _, stderr = run_cli("migraphx", str(database), FINGERPRINT)

    assert code == 1
    assert stderr == (
        f"Error: A different archive with the same filename already exists: {archive.name}\n"
    )


def test_metadata_mismatch_stops_before_staging(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["migraphx"]
    database = make_repository(tmp_path / "repo")
    metadata = metadata_for(profile)
    metadata[profile.archive_name("migraphx")] = (
        "pkgname = migraphx\npkgver = 0.0.1-1\narch = x86_64\n"
    )
    install(monkeypatch, FakeExec(metadata))

    code, _, stderr = run_cli("migraphx", str(database), FINGERPRINT)

    assert code == 1
    assert stderr == "Error: Unexpected package version: migraphx\n"
    assert not (database.parent / profile.archive_name("migraphx")).exists()
    assert not list(database.parent.glob(".migraphx-import.*"))


def test_onnxruntime_requires_the_files_archive(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["onnxruntime"]
    database = make_repository(tmp_path / "repo", "devario-development")
    database.with_name("devario-development.files.tar.gz").unlink()
    install(monkeypatch, FakeExec(metadata_for(profile)))

    code, _, stderr = run_cli("onnxruntime", str(database), FINGERPRINT)

    assert code == 1
    assert stderr == "Error: The matching repository .files archive is missing.\n"


def test_onnxruntime_publishes_all_six_packages(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["onnxruntime"]
    database = make_repository(tmp_path / "repo", "devario-development")
    fake = FakeExec(metadata_for(profile))
    install(monkeypatch, fake)

    code, stdout, stderr = run_cli("onnxruntime", str(database), FINGERPRINT)

    assert (code, stderr) == (0, "")
    published = sorted(path.name for path in database.parent.glob("*.pkg.tar.zst"))
    assert published == sorted(profile.archive_names)
    assert f"Added all 6 ONNX Runtime {profile.version} packages to {database}" in stdout
    shelly = next(command for command in fake.commands if command[0] == "shelly")
    assert [Path(path).name for path in shelly[7:]] == list(profile.archive_names)


def test_failed_publication_retains_the_stage(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["migraphx"]
    database = make_repository(tmp_path / "repo")
    install(monkeypatch, FakeExec(metadata_for(profile)))
    original_replace = Path.replace

    def fail_signature_publication(self: Path, target: Path) -> Path:
        if self.name.endswith(".sig"):
            message = "read-only repository"
            raise OSError(message)
        return original_replace(self, target)

    monkeypatch.setattr(Path, "replace", fail_signature_publication)

    code, _, stderr = run_cli("migraphx", str(database), FINGERPRINT)

    assert code == 1
    assert "Publication failed at" in stderr
    assert "recovery files remain in" in stderr
    stages = list(database.parent.glob(".migraphx-import.*"))
    assert len(stages) == 1
    assert (stages[0] / f"{profile.archive_name('migraphx')}.sig").is_file()


def test_identical_existing_archive_allows_a_reimport(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["migraphx"]
    database = make_repository(tmp_path / "repo")
    archive_name = profile.archive_name("migraphx")
    (database.parent / archive_name).write_bytes(metadata_for(profile)[archive_name].encode())
    install(monkeypatch, FakeExec(metadata_for(profile)))

    code, stdout, stderr = run_cli("migraphx", str(database), FINGERPRINT)

    assert (code, stderr) == (0, "")
    assert f"Added {archive_name} to {database}" in stdout
    assert (database.parent / archive_name).is_file()


def test_failed_devario_verification_stops_before_publication(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.delenv("SKIP_ARCH_SIGNATURE", raising=False)
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    trust_arch_keyring(monkeypatch, tmp_path)
    profile = tool.PROFILES["migraphx"]
    database = make_repository(tmp_path / "repo")
    fake = FakeExec(metadata_for(profile))
    fake.devario_verify_status = 1
    install(monkeypatch, fake)

    code, _, stderr = run_cli("migraphx", str(database), FINGERPRINT)

    assert code == 1
    assert (
        stderr
        == f"Error: Devario signature verification failed: {profile.archive_name('migraphx')}\n"
    )
    assert not (database.parent / profile.archive_name("migraphx")).exists()
    assert not list(database.parent.glob(".migraphx-import.*"))


def test_usage_errors_exit_two() -> None:
    with pytest.raises(SystemExit) as error:
        tool.main([])
    assert error.value.code == 2
