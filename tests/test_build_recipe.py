# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard scripts/build_recipe.py's argument handling and command assembly."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    import types
    from collections.abc import Callable, Generator

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_recipe.py"


def load_module() -> types.ModuleType:
    """Import the script by path; scripts/ is not a package."""
    spec = importlib.util.spec_from_file_location("build_recipe", SCRIPT)
    if spec is None or spec.loader is None:
        msg = f"cannot load {SCRIPT}"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolves annotations through sys.modules.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


build_recipe = load_module()


class Recorder:
    """A monkeypatch stand-in that records calls and returns canned results."""

    def __init__(
        self,
        result: object = None,
        side_effect: Callable[..., object] | None = None,
    ) -> None:
        self.result = result
        self.side_effect = side_effect
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> object:
        self.calls.append((args, kwargs))
        if self.side_effect is not None:
            return self.side_effect(*args, **kwargs)
        return self.result

    @property
    def commands(self) -> list[Any]:
        """The first positional argument of every recorded call."""
        return [args[0] for args, _ in self.calls]


def run_cli(*args: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """Call main() in-process and capture both streams and the exit status."""
    stdout = io.StringIO()
    stderr = io.StringIO()
    base = {key: value for key, value in os.environ.items() if not key.startswith("DEVARIO_BUILD_")}
    saved = dict(os.environ)
    os.environ.clear()
    os.environ.update(base, **(env or {}))
    try:
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            try:
                code = build_recipe.main(list(args))
            except SystemExit as exit_error:
                code = int(exit_error.code or 0)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return code, stdout.getvalue(), stderr.getvalue()


@contextlib.contextmanager
def recipe(name: str = "which") -> Generator[Path]:
    """Create a recipe directory with the files a build would read."""
    with tempfile.TemporaryDirectory() as raw:
        directory = Path(raw) / "recipes" / name
        directory.mkdir(parents=True)
        (directory / "PKGBUILD").write_text("pkgname=which\npkgver=2.25\n")
        (directory / "local.patch").write_text("")
        yield directory


def test_help() -> None:
    code, stdout, _ = run_cli("--help")
    assert code == 0
    assert "RECIPE" in stdout
    assert "--backend" in stdout


def test_no_recipe() -> None:
    code, _, stderr = run_cli()
    assert code == 2
    assert "RECIPE" in stderr


def test_unknown_option() -> None:
    code, _, stderr = run_cli("--bogus", "recipe")
    assert code == 2
    assert "--bogus" in stderr


def test_unknown_backend() -> None:
    code, _, stderr = run_cli("--backend", "docker", "recipe")
    assert code == 2
    assert "docker" in stderr


def test_review_only_rejects_build_flags() -> None:
    for flags in (("--install",), ("--sync-deps",), ("--check",), ("--accept-review",)):
        code, _, stderr = run_cli("--review-only", *flags, "recipe")
        assert code == 2, flags
        assert "--review-only" in stderr


def test_nspawn_rejects_install() -> None:
    code, _, stderr = run_cli("--backend", "nspawn", "--install", "recipe")
    assert code == 2
    assert "host transaction" in stderr


def test_missing_recipe() -> None:
    code, _, stderr = run_cli("no-such-recipe")
    assert code == 1
    assert "no PKGBUILD at no-such-recipe" in stderr


def test_duplicate_names() -> None:
    with tempfile.TemporaryDirectory() as raw:
        first = Path(raw) / "one" / "pkg"
        second = Path(raw) / "two" / "pkg"
        for directory in (first, second):
            directory.mkdir(parents=True)
            (directory / "PKGBUILD").write_text("pkgname=pkg\n")
        code, _, stderr = run_cli(str(first), str(second))
    assert code == 1
    assert "two recipes are named pkg" in stderr


def test_build() -> None:
    with recipe() as directory:
        options = build_recipe.parse_args([str(directory)])
    arguments = build_recipe.shelly_arguments(options, destination="/out", isolated=False)
    assert arguments == [
        "--aur-url",
        build_recipe.AUR_URL,
        "build",
        "--no-confirm",
        "--package-destination",
        "/out",
    ]


def test_passthrough_flags() -> None:
    with recipe() as directory:
        flags = ["--check", "--sync-deps", "--install", str(directory)]
        options = build_recipe.parse_args(flags)
    arguments = build_recipe.shelly_arguments(options, destination="/out", isolated=False)
    assert arguments == [
        "--aur-url",
        build_recipe.AUR_URL,
        "build",
        "--no-confirm",
        "--package-destination",
        "/out",
        "--check",
        "--sync-deps",
        "--install",
    ]


def test_no_check() -> None:
    with recipe() as directory:
        options = build_recipe.parse_args(["--no-check", str(directory)])
    arguments = build_recipe.shelly_arguments(options, destination="/out", isolated=False)
    assert "--no-check" in arguments
    assert "--check" not in arguments


def test_review() -> None:
    with recipe() as directory:
        options = build_recipe.parse_args(["--review-only", str(directory)])
    arguments = build_recipe.shelly_arguments(options, destination=None, isolated=False)
    assert arguments == ["--aur-url", build_recipe.AUR_URL, "build", "--review-only", "--json"]


def test_review_digest() -> None:
    with recipe() as directory:
        options = build_recipe.parse_args(["--accept-review", str(directory)])
    digest = "a" * 64
    arguments = build_recipe.shelly_arguments(
        options, destination="/out", isolated=False, review_digest=digest
    )
    assert arguments == [
        "--aur-url",
        build_recipe.AUR_URL,
        "build",
        "--no-confirm",
        "--review-digest",
        digest,
        "--package-destination",
        "/out",
    ]


def test_isolated() -> None:
    with recipe() as directory:
        options = build_recipe.parse_args(["--sync-deps", "--install", str(directory)])
    arguments = build_recipe.shelly_arguments(options, destination="/artifacts", isolated=True)
    assert arguments == [
        "--aur-url",
        build_recipe.AUR_URL,
        "build",
        "--isolated",
        "--no-confirm",
        "--package-destination",
        "/artifacts",
    ]


def test_volume_names() -> None:
    with recipe() as directory:
        options = build_recipe.parse_args(["--container", "alt", str(directory)])
    assert build_recipe.volume_names(options) == ("alt-db", "alt-cache")


def test_recipe_resolution() -> None:
    with recipe() as directory:
        for argument in (str(directory), str(directory / "PKGBUILD")):
            recipes = build_recipe.resolve_recipes([Path(argument)])
            resolved = [(item.name, item.directory) for item in recipes]
            assert resolved == [("which", directory.resolve())]


def test_relative_out() -> None:
    with recipe() as directory:
        options = build_recipe.parse_args(["--out", "artifacts", str(directory)])
    assert options.out_root.is_absolute()
    assert options.out_root.name == "artifacts"


def test_container_plan() -> None:
    with recipe() as directory, tempfile.TemporaryDirectory() as out:
        destination = Path(out) / "which"
        code, stdout, _ = run_cli("--dry-run", "--out", out, str(directory))
    assert code == 0
    assert f"podman cp {directory}/. devario-recipe-builder:/build/which" in stdout
    assert (
        "podman exec --user devario-build --workdir /build/which devario-recipe-builder "
        "shelly --aur-url https://atoll.seafoam-labs.org build --no-confirm "
        "--package-destination /out PKGBUILD"
    ) in stdout
    assert f"podman cp devario-recipe-builder:/out/PACKAGE {destination}/" in stdout
    assert not destination.exists()


def test_container_plan_review() -> None:
    with recipe() as directory:
        code, stdout, _ = run_cli("--dry-run", "--review-only", str(directory))
    assert code == 0
    assert (
        "shelly --aur-url https://atoll.seafoam-labs.org build --review-only --json PKGBUILD"
        in stdout
    )
    assert "--package-destination" not in stdout


def test_container_plan_accept_review() -> None:
    with recipe() as directory:
        code, stdout, _ = run_cli("--dry-run", "--accept-review", str(directory))
    assert code == 0
    assert (
        "shelly --aur-url https://atoll.seafoam-labs.org build --review-only --json PKGBUILD"
        in stdout
    )
    assert (
        "shelly --aur-url https://atoll.seafoam-labs.org build --no-confirm "
        "--review-digest '<review-digest>' --package-destination /out PKGBUILD"
    ) in stdout


def test_container_override() -> None:
    with recipe() as directory:
        code, stdout, _ = run_cli("--dry-run", "--container", "alt", str(directory))
    assert code == 0
    assert "alt:/build/which" in stdout


def test_environment_overrides() -> None:
    with recipe() as directory, tempfile.TemporaryDirectory() as out:
        code, stdout, _ = run_cli(
            "--dry-run",
            str(directory),
            env={"DEVARIO_BUILD_CONTAINER": "envname", "DEVARIO_BUILD_OUT": out},
        )
        assert "envname:/build/which" in stdout
        assert f"{out}/which/" in stdout
    assert code == 0


def test_nspawn_plan() -> None:
    with recipe() as directory, tempfile.TemporaryDirectory() as out:
        arguments = ("--dry-run", "--backend", "nspawn", "--out", out, str(directory))
        code, stdout, _ = run_cli(*arguments)
        assert (
            f"cd {directory} && shelly --aur-url https://atoll.seafoam-labs.org "
            "build --isolated --no-confirm"
        ) in stdout
        assert f"--package-destination {out}/which" in stdout
        assert f"{directory}/PKGBUILD" in stdout
    assert code == 0
    assert not (Path(out) / "which").exists()


def test_nspawn_plan_accept_review() -> None:
    with recipe() as directory:
        arguments = ("--dry-run", "--backend", "nspawn", "--accept-review", str(directory))
        code, stdout, _ = run_cli(*arguments)
    assert code == 0
    assert "shelly --aur-url https://atoll.seafoam-labs.org build --review-only --json" in stdout
    assert "--isolated --no-confirm --review-digest '<review-digest>'" in stdout


def test_nspawn_plan_review() -> None:
    with recipe() as directory:
        arguments = ("--dry-run", "--backend", "nspawn", "--review-only", str(directory))
        code, stdout, _ = run_cli(*arguments)
    assert code == 0
    assert "shelly --aur-url https://atoll.seafoam-labs.org build --review-only --json" in stdout
    assert "--isolated" not in stdout


def completed(
    returncode: int = 0, stderr: str = "", stdout: str = ""
) -> subprocess.CompletedProcess[str]:
    """A stand-in result for a mocked execute()."""
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout=stdout, stderr=stderr)


DIGEST = "b" * 64
REVIEW_JSON = json.dumps({"schemaVersion": 1, "reviewDigest": DIGEST, "findings": []})


def build_run(
    returncode: int = 0,
    *,
    cancelled: bool = False,
    missing_tool: bool = False,
    key_declined: bool = False,
) -> build_recipe.BuildRun:
    """A stand-in result for a mocked execute_build()."""
    return build_recipe.BuildRun(
        returncode=returncode,
        cancelled=cancelled,
        missing_tool=missing_tool,
        key_declined=key_declined,
    )


def test_digest_parsed_from_json_line(monkeypatch: pytest.MonkeyPatch) -> None:
    result = completed(stdout=f":: progress\n{REVIEW_JSON}\n")
    monkeypatch.setattr(build_recipe, "execute", Recorder(result))
    digest = build_recipe.review_digest(["shelly", "build", "--review-only", "--json"])
    assert digest == DIGEST


def test_review_failure_surfaces_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    result = completed(returncode=1, stderr="bad PKGBUILD")
    monkeypatch.setattr(build_recipe, "execute", Recorder(result))
    with pytest.raises(build_recipe.BuildError) as caught:
        build_recipe.review_digest(["shelly"])
    assert "bad PKGBUILD" in str(caught.value)


def test_missing_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(build_recipe, "execute", Recorder(completed()))
    with pytest.raises(build_recipe.BuildError) as caught:
        build_recipe.review_digest(["shelly"])
    assert "no reviewDigest" in str(caught.value)


def test_markers_and_live_echo() -> None:
    script = (
        "printf 'Build packages from this PKGBUILD? (y/N) Operation cancelled.\\n';"
        "printf 'arch-meson: command not found\\n' >&2; exit 0"
    )
    echo = io.StringIO()
    with contextlib.redirect_stdout(echo):
        run = build_recipe.execute_build(["sh", "-c", script])
    assert run.returncode == 0
    assert run.cancelled
    assert run.missing_tool
    assert "Operation cancelled" in echo.getvalue()
    assert "command not found" in echo.getvalue()


def test_key_decline_marker() -> None:
    script = (
        "printf 'error: Operation cancelled because the "
        "source-signing key import was declined.\\n'; exit 1"
    )
    with contextlib.redirect_stdout(io.StringIO()):
        run = build_recipe.execute_build(["sh", "-c", script])
    assert run.returncode == 1
    assert run.key_declined
    assert not run.cancelled


FP = "6113D89CA825C5CEDD02C87273B35DA54ACB7D10"
FP2 = "AC8E115BF73E2D8D47FA9908E98E9B2D19C6C8BD"


def signing_options(directory: Path) -> build_recipe.Options:
    return build_recipe.parse_args([str(directory)])


def test_fingerprints_parsed() -> None:
    with tempfile.TemporaryDirectory() as raw:
        pkgbuild = Path(raw) / "PKGBUILD"
        pkgbuild.write_text(
            "pkgname=probe\n"
            "# validpgpkeys=(FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF)\n"
            f"validpgpkeys=('{FP.lower()}'  # comment\n"
            f"  '{FP2}')\n"
            f"validpgpkeys+=('{FP}')\n",
        )
        assert build_recipe.pgp_fingerprints(pkgbuild) == [FP, FP2]


def test_v5_fingerprint_is_imported_from_shipped_key() -> None:
    fingerprint = "9F4EC7A0A204BF615341F1560EE22DA76A334BEAC2C2BBF3E883D5EC4E9C91F4"
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(
            f"pkgname=which\nvalidpgpkeys=('{fingerprint}')\n",
        )
        keys = directory / "keys" / "pgp"
        keys.mkdir(parents=True)
        (keys / f"{fingerprint}.asc").write_text("")
        assert build_recipe.pgp_fingerprints(directory / "PKGBUILD") == [fingerprint]
        options = signing_options(directory)
        resolved = build_recipe.resolve_recipes(options.recipes)
        commands = build_recipe.key_import_commands(options, resolved[0])
    assert len(commands) == 1
    assert commands[0][7:] == [
        "gpg",
        "--batch",
        "--import",
        f"/build/which/keys/pgp/{fingerprint}.asc",
    ]


def test_no_validpgpkeys() -> None:
    with recipe() as directory:
        assert build_recipe.pgp_fingerprints(directory / "PKGBUILD") == []
        options = signing_options(directory)
        resolved = build_recipe.resolve_recipes(options.recipes)
        assert build_recipe.key_import_commands(options, resolved[0]) == []


def test_shipped_keys_imported_from_both_locations() -> None:
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(
            f"pkgname=which\nvalidpgpkeys=('{FP}' '{FP2}')\n",
        )
        keys = directory / "keys" / "pgp"
        keys.mkdir(parents=True)
        (keys / f"{FP}.asc").write_text("")
        (directory / f"{FP2}.asc").write_text("")
        options = signing_options(directory)
        resolved = build_recipe.resolve_recipes(options.recipes)
        commands = build_recipe.key_import_commands(options, resolved[0])
    assert len(commands) == 1
    command = commands[0]
    assert command[:7] == [
        "podman",
        "exec",
        "--user",
        "devario-build",
        "--workdir",
        "/build/which",
        "devario-recipe-builder",
    ]
    assert command[7:10] == ["gpg", "--batch", "--import"]
    assert command[10:] == [f"/build/which/keys/pgp/{FP}.asc", f"/build/which/{FP2}.asc"]


def test_unshipped_fingerprint_received() -> None:
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
        options = signing_options(directory)
        resolved = build_recipe.resolve_recipes(options.recipes)
        commands = build_recipe.key_import_commands(options, resolved[0])
    assert len(commands) == 1
    assert commands[0][7:] == ["shelly", "keyring", "recv", "--user", "--no-confirm", FP]


def test_mixed_shipped_and_received() -> None:
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(
            f"pkgname=which\nvalidpgpkeys=('{FP}' '{FP2}')\n",
        )
        keys = directory / "keys" / "pgp"
        keys.mkdir(parents=True)
        (keys / f"{FP}.asc").write_text("")
        options = signing_options(directory)
        resolved = build_recipe.resolve_recipes(options.recipes)
        commands = build_recipe.key_import_commands(options, resolved[0])
    assert len(commands) == 2
    assert commands[0][7:10] == ["gpg", "--batch", "--import"]
    assert commands[1][7:] == ["shelly", "keyring", "recv", "--user", "--no-confirm", FP2]


def test_plan_includes_key_import() -> None:
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
        keys = directory / "keys" / "pgp"
        keys.mkdir(parents=True)
        (keys / f"{FP}.asc").write_text("")
        code, stdout, _ = run_cli("--dry-run", str(directory))
    assert code == 0
    assert (
        "podman exec --user devario-build --workdir /build/which devario-recipe-builder "
        f"gpg --batch --import /build/which/keys/pgp/{FP}.asc"
    ) in stdout


def test_container_key_decline_reports_fingerprint(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
        options = signing_options(directory)
        resolved = build_recipe.resolve_recipes(options.recipes)
        collect = Recorder()
        monkeypatch.setattr(build_recipe, "execute", Recorder(completed()))
        monkeypatch.setattr(
            build_recipe, "execute_build", Recorder(build_run(1, key_declined=True))
        )
        monkeypatch.setattr(build_recipe, "collect_artifacts", collect)
        with pytest.raises(build_recipe.BuildError) as caught:
            build_recipe.build_in_container(options, resolved[0])
    message = str(caught.value)
    assert "source-signing key import" in message
    assert FP in message
    assert "shelly keyring recv --user" in message
    assert "security review" not in message
    assert not collect.calls


def test_nspawn_key_decline_points_at_host_keyring(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
        options = build_recipe.parse_args(["--backend", "nspawn", str(directory)])
        resolved = build_recipe.resolve_recipes(options.recipes)
        monkeypatch.setattr(
            build_recipe, "execute_build", Recorder(build_run(1, key_declined=True))
        )
        with pytest.raises(build_recipe.BuildError) as caught:
            build_recipe.build_with_nspawn(options, resolved[0])
    message = str(caught.value)
    assert FP in message
    assert "host" in message
    assert "podman" not in message


def test_key_import_failure_warns_but_builds(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory:
        (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
        options = signing_options(directory)
        resolved = build_recipe.resolve_recipes(options.recipes)
        stderr = io.StringIO()

        def fake_execute(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            if "keyring" in command:
                return completed(returncode=1, stderr="keyserver unreachable")
            return completed()

        run_build = Recorder(build_run())
        collect = Recorder()
        monkeypatch.setattr(build_recipe, "execute", Recorder(side_effect=fake_execute))
        monkeypatch.setattr(build_recipe, "execute_build", run_build)
        monkeypatch.setattr(build_recipe, "collect_artifacts", collect)
        with contextlib.redirect_stderr(stderr):
            code = build_recipe.build_in_container(options, resolved[0])
    assert code == 0
    assert "key import failed" in stderr.getvalue()
    assert "keyserver unreachable" in stderr.getvalue()
    assert len(run_build.calls) == 1
    assert len(collect.calls) == 1


def execution_options(*flags: str) -> build_recipe.Options:
    with recipe() as directory:
        return build_recipe.parse_args([*flags, str(directory)])


def test_nspawn_review_creates_no_destination(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory, tempfile.TemporaryDirectory() as out:
        flags = ["--backend", "nspawn", "--review-only", "--out", out, str(directory)]
        options = build_recipe.parse_args(flags)
        resolved = build_recipe.resolve_recipes(options.recipes)
        run = Recorder(completed())
        monkeypatch.setattr(build_recipe, "execute", run)
        code = build_recipe.build_with_nspawn(options, resolved[0])
        assert code == 0
        assert "--review-only" in run.calls[-1][0][0]
        assert not (Path(out) / "which").exists()


def test_container_cancellation_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory:
        options = build_recipe.parse_args([str(directory)])
        resolved = build_recipe.resolve_recipes(options.recipes)
        collect = Recorder()
        monkeypatch.setattr(build_recipe, "execute", Recorder(completed()))
        monkeypatch.setattr(build_recipe, "execute_build", Recorder(build_run(cancelled=True)))
        monkeypatch.setattr(build_recipe, "collect_artifacts", collect)
        with pytest.raises(build_recipe.BuildError) as caught:
            build_recipe.build_in_container(options, resolved[0])
    assert "declined the security review" in str(caught.value)
    assert "--accept-review" in str(caught.value)
    assert not collect.calls


def test_container_accept_review_threads_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory, tempfile.TemporaryDirectory() as out:
        options = build_recipe.parse_args(["--accept-review", "--out", out, str(directory)])
        resolved = build_recipe.resolve_recipes(options.recipes)

        def fake_execute(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            if "--review-only" in command:
                return completed(stdout=REVIEW_JSON)
            return completed()

        run_build = Recorder(build_run())
        monkeypatch.setattr(build_recipe, "execute", Recorder(side_effect=fake_execute))
        monkeypatch.setattr(build_recipe, "execute_build", run_build)
        monkeypatch.setattr(build_recipe, "collect_artifacts", Recorder())
        code = build_recipe.build_in_container(options, resolved[0])
    assert code == 0
    arguments = run_build.calls[-1][0][0]
    assert "--review-digest" in arguments
    assert arguments[arguments.index("--review-digest") + 1] == DIGEST


def test_missing_tool_hints_sync_deps(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory:
        options = build_recipe.parse_args([str(directory)])
        resolved = build_recipe.resolve_recipes(options.recipes)
        stderr = io.StringIO()
        monkeypatch.setattr(build_recipe, "execute", Recorder(completed()))
        monkeypatch.setattr(
            build_recipe, "execute_build", Recorder(build_run(127, missing_tool=True))
        )
        with contextlib.redirect_stderr(stderr):
            code = build_recipe.build_in_container(options, resolved[0])
    assert code == 127
    assert "--sync-deps" in stderr.getvalue()


def test_nspawn_accept_review_threads_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    with recipe() as directory, tempfile.TemporaryDirectory() as out:
        flags = ["--backend", "nspawn", "--accept-review", "--out", out, str(directory)]
        options = build_recipe.parse_args(flags)
        resolved = build_recipe.resolve_recipes(options.recipes)

        def fake_build(command: list[str], **_: object) -> build_recipe.BuildRun:
            package = Path(out) / "which" / "which-2.25-1-x86_64.pkg.tar.zst"
            package.write_bytes(b"x")
            assert "--review-digest" in command
            return build_run()

        monkeypatch.setattr(build_recipe, "execute", Recorder(completed(stdout=REVIEW_JSON)))
        monkeypatch.setattr(build_recipe, "execute_build", Recorder(side_effect=fake_build))
        monkeypatch.setattr(build_recipe, "package_metadata", Recorder(""))
        with contextlib.redirect_stdout(io.StringIO()):
            code = build_recipe.build_with_nspawn(options, resolved[0])
    assert code == 0


def test_container_run_failure_surfaces_stderr(monkeypatch: pytest.MonkeyPatch) -> None:
    options = execution_options()
    failure = completed(returncode=125, stderr="name already in use")
    monkeypatch.setattr(build_recipe, "container_exists", Recorder(result=False))
    monkeypatch.setattr(build_recipe, "volume_exists", Recorder(result=True))
    monkeypatch.setattr(build_recipe, "status", Recorder(0))
    monkeypatch.setattr(build_recipe, "execute", Recorder(failure))
    with pytest.raises(build_recipe.BuildError) as caught:
        build_recipe.ensure_container(options)
    assert "name already in use" in str(caught.value)


def test_fresh_drops_container_and_database_only(monkeypatch: pytest.MonkeyPatch) -> None:
    options = execution_options("--fresh")
    run = Recorder(completed())
    monkeypatch.setattr(build_recipe, "container_exists", Recorder(result=True))
    monkeypatch.setattr(build_recipe, "volume_exists", Recorder(result=True))
    monkeypatch.setattr(build_recipe, "status", Recorder(0))
    monkeypatch.setattr(build_recipe, "execute", run)
    build_recipe.ensure_container(options)
    commands = run.commands
    assert ["podman", "rm", "-f", options.container] in commands
    assert ["podman", "volume", "rm", "-f", f"{options.container}-db"] in commands
    both = [
        "podman",
        "volume",
        "rm",
        "-f",
        f"{options.container}-db",
        f"{options.container}-cache",
    ]
    assert both not in commands


def test_create_caps_pids(monkeypatch: pytest.MonkeyPatch) -> None:
    options = execution_options()
    run = Recorder(completed())
    monkeypatch.setattr(build_recipe, "container_exists", Recorder(result=False))
    monkeypatch.setattr(build_recipe, "volume_exists", Recorder(result=True))
    monkeypatch.setattr(build_recipe, "status", Recorder(0))
    monkeypatch.setattr(build_recipe, "execute", run)
    build_recipe.ensure_container(options)
    commands = run.commands
    create = next(command for command in commands if command[:2] == ["podman", "run"])
    limit = create.index("--pids-limit")
    assert create[limit + 1] == str(build_recipe.PIDS_LIMIT)


def test_existing_container_requires_current_pids_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    options = execution_options()
    monkeypatch.setattr(build_recipe, "container_exists", Recorder(result=True))
    monkeypatch.setattr(
        build_recipe,
        "mounted_destinations",
        Recorder({"/var/lib/shelly", "/var/cache/shelly"}),
    )
    monkeypatch.setattr(build_recipe, "container_pids_limit", Recorder("2048"))
    with pytest.raises(build_recipe.BuildError) as caught:
        build_recipe.ensure_container(options)
    assert "caps pids at 2048" in str(caught.value)
    assert "--fresh" in str(caught.value)


def test_existing_container_requires_volumes(monkeypatch: pytest.MonkeyPatch) -> None:
    options = execution_options()
    monkeypatch.setattr(build_recipe, "container_exists", Recorder(result=True))
    monkeypatch.setattr(build_recipe, "mounted_destinations", Recorder(set()))
    with pytest.raises(build_recipe.BuildError) as caught:
        build_recipe.ensure_container(options)
    assert "does not mount" in str(caught.value)
