# SPDX-License-Identifier: GPL-3.0-or-later
"""Guard scripts/build_recipe.py's argument handling and command assembly."""

import contextlib
import importlib.util
import io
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
        for flags in (("--install",), ("--sync-deps",), ("--check",)):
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

    def test_nspawn_plan_review(self) -> None:
        with recipe() as directory:
            arguments = ("--dry-run", "--backend", "nspawn", "--review-only", str(directory))
            code, stdout, _ = run_cli(*arguments)
        self.assertEqual(code, 0)
        self.assertIn("shelly build --review-only --json", stdout)
        self.assertNotIn("--isolated", stdout)


def completed(returncode: int = 0, stderr: str = "") -> subprocess.CompletedProcess[str]:
    """A stand-in result for a mocked execute()."""
    return subprocess.CompletedProcess(args=[], returncode=returncode, stdout="", stderr=stderr)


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
