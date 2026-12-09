# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard scripts/build_recipe.py's argument handling and command assembly."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from collections.abc import Generator
from pathlib import Path
from unittest import mock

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


def run_cli(*args: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    """Call main() in-process and capture both streams and the exit status."""
    stdout = io.StringIO()
    stderr = io.StringIO()
    base = {key: value for key, value in os.environ.items() if not key.startswith("DEVARIO_BUILD_")}
    with (
        mock.patch.dict(os.environ, {**base, **(env or {})}, clear=True),
        contextlib.redirect_stdout(stdout),
        contextlib.redirect_stderr(stderr),
    ):
        try:
            code = build_recipe.main(list(args))
        except SystemExit as exit_error:
            code = int(exit_error.code or 0)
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


class Arguments(unittest.TestCase):
    def test_help(self) -> None:
        code, stdout, _ = run_cli("--help")
        self.assertEqual(code, 0)
        self.assertIn("RECIPE", stdout)
        self.assertIn("--backend", stdout)

    def test_no_recipe(self) -> None:
        code, _, stderr = run_cli()
        self.assertEqual(code, 2)
        self.assertIn("RECIPE", stderr)

    def test_unknown_option(self) -> None:
        code, _, stderr = run_cli("--bogus", "recipe")
        self.assertEqual(code, 2)
        self.assertIn("--bogus", stderr)

    def test_unknown_backend(self) -> None:
        code, _, stderr = run_cli("--backend", "docker", "recipe")
        self.assertEqual(code, 2)
        self.assertIn("docker", stderr)

    def test_review_only_rejects_build_flags(self) -> None:
        for flags in (("--install",), ("--sync-deps",), ("--check",), ("--accept-review",)):
            code, _, stderr = run_cli("--review-only", *flags, "recipe")
            self.assertEqual(code, 2, flags)
            self.assertIn("--review-only", stderr)

    def test_nspawn_rejects_install(self) -> None:
        code, _, stderr = run_cli("--backend", "nspawn", "--install", "recipe")
        self.assertEqual(code, 2)
        self.assertIn("host transaction", stderr)

    def test_missing_recipe(self) -> None:
        code, _, stderr = run_cli("no-such-recipe")
        self.assertEqual(code, 1)
        self.assertIn("no PKGBUILD at no-such-recipe", stderr)

    def test_duplicate_names(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            first = Path(raw) / "one" / "pkg"
            second = Path(raw) / "two" / "pkg"
            for directory in (first, second):
                directory.mkdir(parents=True)
                (directory / "PKGBUILD").write_text("pkgname=pkg\n")
            code, _, stderr = run_cli(str(first), str(second))
        self.assertEqual(code, 1)
        self.assertIn("two recipes are named pkg", stderr)


class CommandAssembly(unittest.TestCase):
    def test_build(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args([str(directory)])
        arguments = build_recipe.shelly_arguments(options, destination="/out", isolated=False)
        self.assertEqual(
            arguments,
            ["build", "--no-confirm", "--package-destination", "/out"],
        )

    def test_passthrough_flags(self) -> None:
        with recipe() as directory:
            flags = ["--check", "--sync-deps", "--install", str(directory)]
            options = build_recipe.parse_args(flags)
        arguments = build_recipe.shelly_arguments(options, destination="/out", isolated=False)
        self.assertEqual(
            arguments,
            [
                "build",
                "--no-confirm",
                "--package-destination",
                "/out",
                "--check",
                "--sync-deps",
                "--install",
            ],
        )

    def test_no_check(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args(["--no-check", str(directory)])
        arguments = build_recipe.shelly_arguments(options, destination="/out", isolated=False)
        self.assertIn("--no-check", arguments)
        self.assertNotIn("--check", arguments)

    def test_review(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args(["--review-only", str(directory)])
        arguments = build_recipe.shelly_arguments(options, destination=None, isolated=False)
        self.assertEqual(arguments, ["build", "--review-only", "--json"])

    def test_review_digest(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args(["--accept-review", str(directory)])
        digest = "a" * 64
        arguments = build_recipe.shelly_arguments(
            options, destination="/out", isolated=False, review_digest=digest
        )
        self.assertEqual(
            arguments,
            ["build", "--no-confirm", "--review-digest", digest, "--package-destination", "/out"],
        )

    def test_isolated(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args(["--sync-deps", "--install", str(directory)])
        arguments = build_recipe.shelly_arguments(options, destination="/artifacts", isolated=True)
        self.assertEqual(
            arguments,
            ["build", "--isolated", "--no-confirm", "--package-destination", "/artifacts"],
        )

    def test_volume_names(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args(["--container", "alt", str(directory)])
        self.assertEqual(build_recipe.volume_names(options), ("alt-db", "alt-cache"))

    def test_recipe_resolution(self) -> None:
        with recipe() as directory:
            for argument in (str(directory), str(directory / "PKGBUILD")):
                recipes = build_recipe.resolve_recipes([Path(argument)])
                resolved = [(item.name, item.directory) for item in recipes]
                self.assertEqual(resolved, [("which", directory.resolve())])

    def test_relative_out(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args(["--out", "artifacts", str(directory)])
        self.assertTrue(options.out_root.is_absolute())
        self.assertEqual(options.out_root.name, "artifacts")


class Plans(unittest.TestCase):
    def test_container_plan(self) -> None:
        with recipe() as directory, tempfile.TemporaryDirectory() as out:
            destination = Path(out) / "which"
            code, stdout, _ = run_cli("--dry-run", "--out", out, str(directory))
        self.assertEqual(code, 0)
        self.assertIn(f"podman cp {directory}/. devario-recipe-builder:/build/which", stdout)
        self.assertIn(
            "podman exec --user devario-build --workdir /build/which devario-recipe-builder "
            "shelly build --no-confirm --package-destination /out PKGBUILD",
            stdout,
        )
        self.assertIn(f"podman cp devario-recipe-builder:/out/PACKAGE {destination}/", stdout)
        self.assertFalse(destination.exists())

    def test_container_plan_review(self) -> None:
        with recipe() as directory:
            code, stdout, _ = run_cli("--dry-run", "--review-only", str(directory))
        self.assertEqual(code, 0)
        self.assertIn("shelly build --review-only --json PKGBUILD", stdout)
        self.assertNotIn("--package-destination", stdout)

    def test_container_plan_accept_review(self) -> None:
        with recipe() as directory:
            code, stdout, _ = run_cli("--dry-run", "--accept-review", str(directory))
        self.assertEqual(code, 0)
        self.assertIn("shelly build --review-only --json PKGBUILD", stdout)
        self.assertIn(
            "shelly build --no-confirm --review-digest '<review-digest>' "
            "--package-destination /out PKGBUILD",
            stdout,
        )

    def test_container_override(self) -> None:
        with recipe() as directory:
            code, stdout, _ = run_cli("--dry-run", "--container", "alt", str(directory))
        self.assertEqual(code, 0)
        self.assertIn("alt:/build/which", stdout)

    def test_environment_overrides(self) -> None:
        with recipe() as directory, tempfile.TemporaryDirectory() as out:
            code, stdout, _ = run_cli(
                "--dry-run",
                str(directory),
                env={"DEVARIO_BUILD_CONTAINER": "envname", "DEVARIO_BUILD_OUT": out},
            )
            self.assertIn("envname:/build/which", stdout)
            self.assertIn(f"{out}/which/", stdout)
        self.assertEqual(code, 0)

    def test_nspawn_plan(self) -> None:
        with recipe() as directory, tempfile.TemporaryDirectory() as out:
            arguments = ("--dry-run", "--backend", "nspawn", "--out", out, str(directory))
            code, stdout, _ = run_cli(*arguments)
            self.assertIn(f"cd {directory} && shelly build --isolated --no-confirm", stdout)
            self.assertIn(f"--package-destination {out}/which", stdout)
            self.assertIn(f"{directory}/PKGBUILD", stdout)
        self.assertEqual(code, 0)
        self.assertFalse((Path(out) / "which").exists())

    def test_nspawn_plan_accept_review(self) -> None:
        with recipe() as directory:
            arguments = ("--dry-run", "--backend", "nspawn", "--accept-review", str(directory))
            code, stdout, _ = run_cli(*arguments)
        self.assertEqual(code, 0)
        self.assertIn("shelly build --review-only --json", stdout)
        self.assertIn("--isolated --no-confirm --review-digest '<review-digest>'", stdout)

    def test_nspawn_plan_review(self) -> None:
        with recipe() as directory:
            arguments = ("--dry-run", "--backend", "nspawn", "--review-only", str(directory))
            code, stdout, _ = run_cli(*arguments)
        self.assertEqual(code, 0)
        self.assertIn("shelly build --review-only --json", stdout)
        self.assertNotIn("--isolated", stdout)


def completed(
    returncode: int = 0, stderr: str = "", stdout: str = ""
) -> subprocess.CompletedProcess[str]:
    """A stand-in result for a mocked execute()."""
    return subprocess.CompletedProcess(
        args=[], returncode=returncode, stdout=stdout, stderr=stderr
    )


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


class ReviewPass(unittest.TestCase):
    def test_digest_parsed_from_json_line(self) -> None:
        result = completed(stdout=f":: progress\n{REVIEW_JSON}\n")
        with mock.patch.object(build_recipe, "execute", return_value=result):
            digest = build_recipe.review_digest(["shelly", "build", "--review-only", "--json"])
        self.assertEqual(digest, DIGEST)

    def test_review_failure_surfaces_stderr(self) -> None:
        result = completed(returncode=1, stderr="bad PKGBUILD")
        with (
            mock.patch.object(build_recipe, "execute", return_value=result),
            self.assertRaises(build_recipe.BuildError) as caught,
        ):
            build_recipe.review_digest(["shelly"])
        self.assertIn("bad PKGBUILD", str(caught.exception))

    def test_missing_digest(self) -> None:
        with (
            mock.patch.object(build_recipe, "execute", return_value=completed()),
            self.assertRaises(build_recipe.BuildError) as caught,
        ):
            build_recipe.review_digest(["shelly"])
        self.assertIn("no reviewDigest", str(caught.exception))


class StreamedBuild(unittest.TestCase):
    def test_markers_and_live_echo(self) -> None:
        script = (
            "printf 'Build packages from this PKGBUILD? (y/N) Operation cancelled.\\n';"
            "printf 'arch-meson: command not found\\n' >&2; exit 0"
        )
        echo = io.StringIO()
        with contextlib.redirect_stdout(echo):
            run = build_recipe.execute_build(["sh", "-c", script])
        self.assertEqual(run.returncode, 0)
        self.assertTrue(run.cancelled)
        self.assertTrue(run.missing_tool)
        self.assertIn("Operation cancelled", echo.getvalue())
        self.assertIn("command not found", echo.getvalue())

    def test_key_decline_marker(self) -> None:
        script = (
            "printf 'error: Operation cancelled because the "
            "source-signing key import was declined.\\n'; exit 1"
        )
        with contextlib.redirect_stdout(io.StringIO()):
            run = build_recipe.execute_build(["sh", "-c", script])
        self.assertEqual(run.returncode, 1)
        self.assertTrue(run.key_declined)
        self.assertFalse(run.cancelled)


FP = "6113D89CA825C5CEDD02C87273B35DA54ACB7D10"
FP2 = "AC8E115BF73E2D8D47FA9908E98E9B2D19C6C8BD"


class SourceSigningKeys(unittest.TestCase):
    def options(self, directory: Path) -> build_recipe.Options:
        return build_recipe.parse_args([str(directory)])

    def test_fingerprints_parsed(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            pkgbuild = Path(raw) / "PKGBUILD"
            pkgbuild.write_text(
                "pkgname=probe\n"
                "# validpgpkeys=(FFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFF)\n"
                f"validpgpkeys=('{FP.lower()}'  # comment\n"
                f"  '{FP2}')\n"
                f"validpgpkeys+=('{FP}')\n",
            )
            self.assertEqual(build_recipe.pgp_fingerprints(pkgbuild), [FP, FP2])

    def test_no_validpgpkeys(self) -> None:
        with recipe() as directory:
            self.assertEqual(build_recipe.pgp_fingerprints(directory / "PKGBUILD"), [])
            options = self.options(directory)
            resolved = build_recipe.resolve_recipes(options.recipes)
            self.assertEqual(build_recipe.key_import_commands(options, resolved[0]), [])

    def test_shipped_keys_imported_from_both_locations(self) -> None:
        with recipe() as directory:
            (directory / "PKGBUILD").write_text(
                f"pkgname=which\nvalidpgpkeys=('{FP}' '{FP2}')\n",
            )
            keys = directory / "keys" / "pgp"
            keys.mkdir(parents=True)
            (keys / f"{FP}.asc").write_text("")
            (directory / f"{FP2}.asc").write_text("")
            options = self.options(directory)
            resolved = build_recipe.resolve_recipes(options.recipes)
            commands = build_recipe.key_import_commands(options, resolved[0])
        self.assertEqual(len(commands), 1)
        command = commands[0]
        self.assertEqual(
            command[:7],
            [
                "podman",
                "exec",
                "--user",
                "devario-build",
                "--workdir",
                "/build/which",
                "devario-recipe-builder",
            ],
        )
        self.assertEqual(command[7:10], ["gpg", "--batch", "--import"])
        self.assertEqual(
            command[10:],
            [f"/build/which/keys/pgp/{FP}.asc", f"/build/which/{FP2}.asc"],
        )

    def test_unshipped_fingerprint_received(self) -> None:
        with recipe() as directory:
            (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
            options = self.options(directory)
            resolved = build_recipe.resolve_recipes(options.recipes)
            commands = build_recipe.key_import_commands(options, resolved[0])
        self.assertEqual(len(commands), 1)
        self.assertEqual(
            commands[0][7:],
            ["shelly", "keyring", "recv", "--user", "--no-confirm", FP],
        )

    def test_mixed_shipped_and_received(self) -> None:
        with recipe() as directory:
            (directory / "PKGBUILD").write_text(
                f"pkgname=which\nvalidpgpkeys=('{FP}' '{FP2}')\n",
            )
            keys = directory / "keys" / "pgp"
            keys.mkdir(parents=True)
            (keys / f"{FP}.asc").write_text("")
            options = self.options(directory)
            resolved = build_recipe.resolve_recipes(options.recipes)
            commands = build_recipe.key_import_commands(options, resolved[0])
        self.assertEqual(len(commands), 2)
        self.assertEqual(commands[0][7:10], ["gpg", "--batch", "--import"])
        self.assertEqual(
            commands[1][7:],
            ["shelly", "keyring", "recv", "--user", "--no-confirm", FP2],
        )

    def test_plan_includes_key_import(self) -> None:
        with recipe() as directory:
            (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
            keys = directory / "keys" / "pgp"
            keys.mkdir(parents=True)
            (keys / f"{FP}.asc").write_text("")
            code, stdout, _ = run_cli("--dry-run", str(directory))
        self.assertEqual(code, 0)
        self.assertIn(
            "podman exec --user devario-build --workdir /build/which devario-recipe-builder "
            f"gpg --batch --import /build/which/keys/pgp/{FP}.asc",
            stdout,
        )

    def test_container_key_decline_reports_fingerprint(self) -> None:
        with recipe() as directory:
            (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
            options = self.options(directory)
            resolved = build_recipe.resolve_recipes(options.recipes)
            with (
                mock.patch.object(build_recipe, "execute", return_value=completed()),
                mock.patch.object(
                    build_recipe,
                    "execute_build",
                    return_value=build_run(1, key_declined=True),
                ),
                mock.patch.object(build_recipe, "collect_artifacts") as collect,
                self.assertRaises(build_recipe.BuildError) as caught,
            ):
                build_recipe.build_in_container(options, resolved[0])
        message = str(caught.exception)
        self.assertIn("source-signing key import", message)
        self.assertIn(FP, message)
        self.assertIn("shelly keyring recv --user", message)
        self.assertNotIn("security review", message)
        collect.assert_not_called()

    def test_nspawn_key_decline_points_at_host_keyring(self) -> None:
        with recipe() as directory:
            (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
            options = build_recipe.parse_args(["--backend", "nspawn", str(directory)])
            resolved = build_recipe.resolve_recipes(options.recipes)
            with (
                mock.patch.object(
                    build_recipe,
                    "execute_build",
                    return_value=build_run(1, key_declined=True),
                ),
                self.assertRaises(build_recipe.BuildError) as caught,
            ):
                build_recipe.build_with_nspawn(options, resolved[0])
        message = str(caught.exception)
        self.assertIn(FP, message)
        self.assertIn("host", message)
        self.assertNotIn("podman", message)

    def test_key_import_failure_warns_but_builds(self) -> None:
        with recipe() as directory:
            (directory / "PKGBUILD").write_text(f"pkgname=which\nvalidpgpkeys=({FP})\n")
            options = self.options(directory)
            resolved = build_recipe.resolve_recipes(options.recipes)
            stderr = io.StringIO()

            def fake_execute(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
                if "keyring" in command:
                    return completed(returncode=1, stderr="keyserver unreachable")
                return completed()

            with (
                mock.patch.object(build_recipe, "execute", side_effect=fake_execute),
                mock.patch.object(
                    build_recipe, "execute_build", return_value=build_run()
                ) as run_build,
                mock.patch.object(build_recipe, "collect_artifacts") as collect,
                contextlib.redirect_stderr(stderr),
            ):
                code = build_recipe.build_in_container(options, resolved[0])
        self.assertEqual(code, 0)
        self.assertIn("key import failed", stderr.getvalue())
        self.assertIn("keyserver unreachable", stderr.getvalue())
        run_build.assert_called_once()
        collect.assert_called_once()


class Execution(unittest.TestCase):
    def options(self, *flags: str) -> build_recipe.Options:
        with recipe() as directory:
            return build_recipe.parse_args([*flags, str(directory)])

    def test_nspawn_review_creates_no_destination(self) -> None:
        with recipe() as directory, tempfile.TemporaryDirectory() as out:
            flags = ["--backend", "nspawn", "--review-only", "--out", out, str(directory)]
            options = build_recipe.parse_args(flags)
            resolved = build_recipe.resolve_recipes(options.recipes)
            with mock.patch.object(build_recipe, "execute", return_value=completed()) as run:
                code = build_recipe.build_with_nspawn(options, resolved[0])
            self.assertEqual(code, 0)
            self.assertIn("--review-only", run.call_args.args[0])
            self.assertFalse((Path(out) / "which").exists())

    def test_container_cancellation_is_reported(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args([str(directory)])
            resolved = build_recipe.resolve_recipes(options.recipes)
            with (
                mock.patch.object(build_recipe, "execute", return_value=completed()),
                mock.patch.object(
                    build_recipe, "execute_build", return_value=build_run(cancelled=True)
                ),
                mock.patch.object(build_recipe, "collect_artifacts") as collect,
                self.assertRaises(build_recipe.BuildError) as caught,
            ):
                build_recipe.build_in_container(options, resolved[0])
        self.assertIn("declined the security review", str(caught.exception))
        self.assertIn("--accept-review", str(caught.exception))
        collect.assert_not_called()

    def test_container_accept_review_threads_digest(self) -> None:
        with recipe() as directory, tempfile.TemporaryDirectory() as out:
            options = build_recipe.parse_args(["--accept-review", "--out", out, str(directory)])
            resolved = build_recipe.resolve_recipes(options.recipes)

            def fake_execute(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
                if "--review-only" in command:
                    return completed(stdout=REVIEW_JSON)
                return completed()

            with (
                mock.patch.object(build_recipe, "execute", side_effect=fake_execute),
                mock.patch.object(
                    build_recipe, "execute_build", return_value=build_run()
                ) as run_build,
                mock.patch.object(build_recipe, "collect_artifacts"),
            ):
                code = build_recipe.build_in_container(options, resolved[0])
        self.assertEqual(code, 0)
        arguments = run_build.call_args.args[0]
        self.assertIn("--review-digest", arguments)
        self.assertEqual(arguments[arguments.index("--review-digest") + 1], DIGEST)

    def test_missing_tool_hints_sync_deps(self) -> None:
        with recipe() as directory:
            options = build_recipe.parse_args([str(directory)])
            resolved = build_recipe.resolve_recipes(options.recipes)
            stderr = io.StringIO()
            with (
                mock.patch.object(build_recipe, "execute", return_value=completed()),
                mock.patch.object(
                    build_recipe, "execute_build", return_value=build_run(127, missing_tool=True)
                ),
                contextlib.redirect_stderr(stderr),
            ):
                code = build_recipe.build_in_container(options, resolved[0])
        self.assertEqual(code, 127)
        self.assertIn("--sync-deps", stderr.getvalue())

    def test_nspawn_accept_review_threads_digest(self) -> None:
        with recipe() as directory, tempfile.TemporaryDirectory() as out:
            flags = ["--backend", "nspawn", "--accept-review", "--out", out, str(directory)]
            options = build_recipe.parse_args(flags)
            resolved = build_recipe.resolve_recipes(options.recipes)

            def fake_build(command: list[str], **_: object) -> build_recipe.BuildRun:
                package = Path(out) / "which" / "which-2.25-1-x86_64.pkg.tar.zst"
                package.write_bytes(b"x")
                self.assertIn("--review-digest", command)
                return build_run()

            with (
                mock.patch.object(
                    build_recipe, "execute", return_value=completed(stdout=REVIEW_JSON)
                ),
                mock.patch.object(build_recipe, "execute_build", side_effect=fake_build),
                mock.patch.object(build_recipe, "package_metadata", return_value=""),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                code = build_recipe.build_with_nspawn(options, resolved[0])
        self.assertEqual(code, 0)

    def test_container_run_failure_surfaces_stderr(self) -> None:
        options = self.options()
        failure = completed(returncode=125, stderr="name already in use")
        with (
            mock.patch.object(build_recipe, "container_exists", return_value=False),
            mock.patch.object(build_recipe, "volume_exists", return_value=True),
            mock.patch.object(build_recipe, "status", return_value=0),
            mock.patch.object(build_recipe, "execute", return_value=failure),
            self.assertRaises(build_recipe.BuildError) as caught,
        ):
            build_recipe.ensure_container(options)
        self.assertIn("name already in use", str(caught.exception))

    def test_fresh_drops_container_and_database_only(self) -> None:
        options = self.options("--fresh")
        with (
            mock.patch.object(build_recipe, "container_exists", return_value=True),
            mock.patch.object(build_recipe, "volume_exists", return_value=True),
            mock.patch.object(build_recipe, "status", return_value=0),
            mock.patch.object(build_recipe, "execute", return_value=completed()) as run,
        ):
            build_recipe.ensure_container(options)
        commands = [call.args[0] for call in run.call_args_list]
        self.assertIn(["podman", "rm", "-f", options.container], commands)
        self.assertIn(["podman", "volume", "rm", "-f", f"{options.container}-db"], commands)
        both = [
            "podman",
            "volume",
            "rm",
            "-f",
            f"{options.container}-db",
            f"{options.container}-cache",
        ]
        self.assertNotIn(both, commands)

    def test_create_caps_pids(self) -> None:
        options = self.options()
        with (
            mock.patch.object(build_recipe, "container_exists", return_value=False),
            mock.patch.object(build_recipe, "volume_exists", return_value=True),
            mock.patch.object(build_recipe, "status", return_value=0),
            mock.patch.object(build_recipe, "execute", return_value=completed()) as run,
        ):
            build_recipe.ensure_container(options)
        commands = [call.args[0] for call in run.call_args_list]
        create = next(command for command in commands if command[:2] == ["podman", "run"])
        limit = create.index("--pids-limit")
        self.assertEqual(create[limit + 1], str(build_recipe.PIDS_LIMIT))

    def test_existing_container_requires_current_pids_limit(self) -> None:
        options = self.options()
        with (
            mock.patch.object(build_recipe, "container_exists", return_value=True),
            mock.patch.object(
                build_recipe,
                "mounted_destinations",
                return_value={"/var/lib/shelly", "/var/cache/shelly"},
            ),
            mock.patch.object(build_recipe, "container_pids_limit", return_value="2048"),
            self.assertRaises(build_recipe.BuildError) as caught,
        ):
            build_recipe.ensure_container(options)
        self.assertIn("caps pids at 2048", str(caught.exception))
        self.assertIn("--fresh", str(caught.exception))

    def test_existing_container_requires_volumes(self) -> None:
        options = self.options()
        with (
            mock.patch.object(build_recipe, "container_exists", return_value=True),
            mock.patch.object(build_recipe, "mounted_destinations", return_value=set()),
            self.assertRaises(build_recipe.BuildError) as caught,
        ):
            build_recipe.ensure_container(options)
        self.assertIn("does not mount", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
