#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
# SPDX-License-Identifier: GPL-3.0-or-later
"""Build Devario recipes in a disposable environment and collect the packages.

The default backend is a rootless podman container running the published
Devario base image: the container, not the host, is the isolation boundary, and
the host package database is never touched. The first build provisions the
toolchain from the signed repositories into named volumes; later builds reuse
it. ``--backend nspawn`` runs ``shelly build --isolated`` on the host instead,
which needs systemd-nspawn, util-linux unshare and an invoking-user-preserving
elevator such as sudo, and is the only lane that can use Shelly's isolation.

Measured constraints encoded here (podman 6.2 / crun):

* Shelly state must live on named volumes. On the image's overlay layer RLPM
  fails to move a replaced record aside (``CrossDeviceRename``), so a
  transaction that upgrades an image-recorded package aborts. A volume starts
  with an empty database and provisions the full closure instead. A populated
  volume belongs to one root tree, which is why ``--fresh`` also drops the
  container.
* Shelly refuses to build as root (``BuilderMustNotRunAsRoot``), so
  provisioning creates the unprivileged ``devario-build`` account.
* The container is created with an explicit ``--pids-limit``. Podman's default
  of 2048 is a hard cap that suites fanning out per CPU exhaust — Go's std
  suite then aborts on ``fork/exec …: resource temporarily unavailable``
  rather than on a failing test. A container created with a different limit
  is refused with a ``--fresh`` hint, since the cap is fixed at creation.
* The published image carries ``/tmp`` as 0755, which breaks ``config.guess``;
  provisioning restores 1777 as a normal install has it.
* Recipes are copied in rather than bind-mounted: a bind mount would hand the
  build root-owned files through the rootless uid mapping and would let the
  build write ``src/`` and ``pkg/`` into the checkout.
* The container lane cannot run ``--isolated`` or dependency plans. Nspawn
  roots are always fresh and cannot run ``--install``, because Shelly would
  install the exported archives through the host transaction.
* Shelly gates builds with security findings behind a confirmation prompt,
  and ``--no-confirm`` answers it with No — while still exiting 0. A plain
  build of such a recipe is therefore declined, not built. ``--accept-review``
  accepts explicitly: it runs the review pass first and pins the build to the
  reviewed digest, so the build only proceeds against the exact reviewed inputs.
* Shelly also requires every ``validpgpkeys`` fingerprint in the build user's
  source-signing keyring and cancels the build (exit 1) when an import prompt
  is declined. Each build therefore imports the recipe's shipped
  ``<fingerprint>.asc`` keys first and receives any missing fingerprint with
  ``shelly keyring recv --user``, so a fresh container needs no manual keyring
  setup.

Usage examples::

    scripts/build_recipe.py devario-libs/argon2
    scripts/build_recipe.py -s -c devario-libs/argon2 devario-libs/zstd
    scripts/build_recipe.py --review-only devario-core/hyprland-cli
    scripts/build_recipe.py -s -c --accept-review devario-core/xapp
    scripts/build_recipe.py --backend nspawn devario-libs/argon2
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import TYPE_CHECKING, NoReturn

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence

PROG = Path(__file__).name
DEFAULT_IMAGE = "ghcr.io/seafoam-labs/devario:base"
DEFAULT_CONTAINER = "devario-recipe-builder"
# A user-visible artifact location, not a temporary file.
DEFAULT_OUT = "/var/tmp/devario-recipe-out"  # noqa: S108
BUILD_USER = "devario-build"
BUILD_UID = 1000
BUILD_GID = 1000
PROVISION_MARKER = "/etc/sudoers.d/devario-builder"
# Podman's own default is 2048 pids, which large per-CPU test suites exhaust:
# Go's std suite dies on fork/exec EAGAIN well before any test fails. Give the
# builder a generous but still bounded process budget instead.
PIDS_LIMIT = 16384
BACKENDS = ("podman", "nspawn")
ELEVATORS = ("sudo", "doas", "run0", "pkexec")
# Devario's AUR service; Shelly's compiled default points at archlinux.org.
AUR_URL = "https://atoll.seafoam-labs.org"
# Shelly exits 0 when --no-confirm declines its security prompt, so the build
# output is the only place a cancellation can be told apart from a build.
CANCEL_MARKER = "Operation cancelled"
# A declined source-signing key import exits 1, unlike the security review.
KEY_DECLINE_MARKER = "source-signing key import was declined"
MISSING_TOOL_MARKER = "command not found"
DIGEST_PLACEHOLDER = "<review-digest>"

# Runs inside the container as root. The account, the sudoers drop-in and the
# writable directories mirror what the nspawn build lane stages on the host.
PROVISION_SCRIPT = r"""set -euo pipefail
user=$1
uid=$2
gid=$3

shelly sync -n
shelly install standard --no-confirm devario-devel git sudo python

groupadd -f -g "$gid" "$user"
useradd -m -u "$uid" -g "$gid" -s /usr/bin/bash "$user"
groupadd -f wheel
usermod -aG wheel "$user"
install -d -m 0750 /etc/sudoers.d
printf '%s\n' "$user ALL=(ALL) NOPASSWD: /usr/bin/shelly, /usr/sbin/shelly" \
    > /etc/sudoers.d/devario-builder
chmod 0440 /etc/sudoers.d/devario-builder
install -d -m 0755 /build /out
chown "$uid:$gid" /build /out
# Mirror the host lane's logind-provided runtime directory; shelly exports
# XDG_RUNTIME_DIR=/run/user/<uid> to build subprocesses.
install -d -m 0700 -o "$uid" -g "$gid" "/run/user/$uid"
"""

EPILOG = """\
environment:
  DEVARIO_BUILD_BACKEND, DEVARIO_BUILD_IMAGE, DEVARIO_BUILD_CONTAINER,
  DEVARIO_BUILD_OUT

the first podman build provisions about 1 GB from the signed repositories and
takes roughly 30 s; later builds reuse the container and its volumes
"""


class BuildError(Exception):
    """The build cannot continue."""


class UsageError(BuildError):
    """The command line is unusable."""


def log(message: str) -> None:
    """Write a progress line to stderr, keeping stdout for build output."""
    sys.stderr.write(f"{PROG}: {message}\n")


def fail(message: str) -> NoReturn:
    """Abort the run with an operational error."""
    raise BuildError(message)


def fail_usage(message: str) -> NoReturn:
    """Abort the run with a command-line error."""
    raise UsageError(message)


def require(tool: str) -> str:
    """Return the absolute path of an executable or stop the run."""
    path = which(tool)
    if path is None:
        fail(f"{tool} is not installed")
    return path


def execute(
    command: Sequence[str],
    *,
    capture: bool = False,
    stdin_text: str | None = None,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command without a shell, resolving its executable through PATH."""
    resolved = [require(command[0]), *command[1:]]
    # The executable is an absolute path and no shell is involved.
    return subprocess.run(  # noqa: S603
        resolved,
        check=False,
        capture_output=capture,
        text=True,
        input=stdin_text,
        cwd=cwd,
    )


def status(command: Sequence[str]) -> int:
    """Run a command and return its exit status."""
    return execute(command).returncode


def checked(command: Sequence[str], action: str) -> None:
    """Run a quiet command, surfacing its stderr if it fails."""
    result = execute(command, capture=True)
    if result.returncode != 0:
        fail(f"could not {action}: {result.stderr.strip()}")


def stdout(command: Sequence[str]) -> str:
    """Run a command and return its stripped standard output."""
    return execute(command, capture=True).stdout.strip()


@dataclass(frozen=True, slots=True)
class BuildRun:
    """What a streamed build revealed besides its exit status."""

    returncode: int
    cancelled: bool
    missing_tool: bool
    key_declined: bool = False


def execute_build(command: Sequence[str], *, cwd: Path | None = None) -> BuildRun:
    """Run a build, echoing output live while watching for known markers.

    stderr is merged into stdout so the echo stays in order.
    """
    resolved = [require(command[0]), *command[1:]]
    cancelled = missing_tool = key_declined = False
    # The executable is an absolute path and no shell is involved.
    with subprocess.Popen(  # noqa: S603
        resolved,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        cwd=cwd,
    ) as process:
        if process.stdout is not None:
            for line in process.stdout:
                sys.stdout.write(line)
                key_declined |= KEY_DECLINE_MARKER in line
                # The key-decline line also says "Operation cancelled"; it is
                # not the security review.
                cancelled |= CANCEL_MARKER in line and KEY_DECLINE_MARKER not in line
                missing_tool |= MISSING_TOOL_MARKER in line
        code = process.wait()
    return BuildRun(
        returncode=code,
        cancelled=cancelled,
        missing_tool=missing_tool,
        key_declined=key_declined,
    )


def review_digest(command: Sequence[str], *, cwd: Path | None = None) -> str:
    """Run a --review-only pass and return the digest the build must match."""
    result = execute(command, capture=True, cwd=cwd)
    if result.returncode != 0:
        fail(f"the review pass failed: {result.stderr.strip()}")
    # The JSON occupies one stdout line; progress lines may surround it.
    for line in reversed(result.stdout.splitlines()):
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict) and isinstance(payload.get("reviewDigest"), str):
            return payload["reviewDigest"]
    fail("the review pass printed no reviewDigest")


def fail_review_declined(name: str) -> NoReturn:
    """Report a security-prompt cancellation, which Shelly masks as exit 0."""
    fail(
        f"Shelly declined the security review for {name} and exited 0 without building; "
        "inspect findings with --review-only, then rerun with --accept-review",
    )


def fail_key_import_declined(name: str, directory: Path, *, backend: str) -> NoReturn:
    """Report a source-signing key cancellation, which exits 1 before any build."""
    fingerprints = pgp_fingerprints(directory / "PKGBUILD")
    listed = ", ".join(fingerprints) or "see validpgpkeys in the PKGBUILD"
    if backend == "nspawn":
        where = "into the invoking user's keyring on the host"
        remedy = "shelly keyring recv --user --no-confirm <fingerprint>"
    else:
        where = f"into the {BUILD_USER} keyring in the build container"
        remedy = (
            f"podman exec --user {BUILD_USER} <container> "
            "shelly keyring recv --user --no-confirm <fingerprint>"
        )
    fail(
        f"Shelly declined the source-signing key import for {name}: "
        f"{listed} must be present {where}; "
        f"receive them with {remedy}, "
        "or ship keys/pgp/<fingerprint>.asc in the recipe",
    )


def pgp_fingerprints(pkgbuild: Path) -> list[str]:
    """Return the validpgpkeys fingerprints declared by a PKGBUILD."""
    try:
        text = pkgbuild.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    lines = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
    fingerprints: list[str] = []
    for block in re.findall(r"validpgpkeys\+?=\s*\(([^)]*)\)", "\n".join(lines)):
        for fingerprint in re.findall(
            r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{40}(?:[0-9A-Fa-f]{24})?(?![0-9A-Fa-f])",
            block,
        ):
            normalized = fingerprint.upper()
            if normalized not in fingerprints:
                fingerprints.append(normalized)
    return fingerprints


def key_import_commands(options: Options, recipe: Recipe) -> list[list[str]]:
    """Commands that satisfy validpgpkeys before the build asks for an import.

    Shipped keys are named <fingerprint>.asc, under keys/pgp/ or at the recipe
    root; fingerprints without a shipped file are received from the keyserver.
    """
    fingerprints = pgp_fingerprints(recipe.directory / "PKGBUILD")
    if not fingerprints:
        return []
    build_dir = f"/build/{recipe.name}"
    shipped: dict[str, str] = {}
    for pattern in ("keys/pgp/*.asc", "*.asc"):
        for path in sorted(recipe.directory.glob(pattern)):
            relative = path.relative_to(recipe.directory)
            shipped.setdefault(path.stem.upper(), f"{build_dir}/{relative}")
    prefix = [
        "podman",
        "exec",
        "--user",
        BUILD_USER,
        "--workdir",
        build_dir,
        options.container,
    ]
    commands: list[list[str]] = []
    local = [shipped[fingerprint] for fingerprint in fingerprints if fingerprint in shipped]
    if local:
        commands.append([*prefix, "gpg", "--batch", "--import", *local])
    missing = [fingerprint for fingerprint in fingerprints if fingerprint not in shipped]
    if missing:
        commands.append([*prefix, "shelly", "keyring", "recv", "--user", "--no-confirm", *missing])
    return commands


def print_command(command: Sequence[str], *, cwd: Path | None = None) -> None:
    """Print a command the way a shell would need it."""
    prefix = f"cd {shlex.quote(str(cwd))} && " if cwd is not None else ""
    sys.stdout.write(f"{prefix}{shlex.join(command)}\n")


@dataclass(frozen=True, slots=True)
class Options:
    """Everything a run needs, already validated."""

    backend: str
    image: str
    container: str
    out_root: Path
    check: bool | None
    sync_deps: bool
    install: bool
    review_only: bool
    accept_review: bool
    fresh: bool
    cleanup: bool
    dry_run: bool
    recipes: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class Recipe:
    """A resolved recipe directory plus the name used for /build and artifacts."""

    directory: Path
    name: str


def parse_args(argv: Sequence[str]) -> Options:
    """Parse and validate the command line."""
    parser = argparse.ArgumentParser(
        prog=PROG,
        description=(
            "Build Devario recipes in a disposable, isolated environment and "
            "collect the resulting packages."
        ),
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        allow_abbrev=False,
    )
    parser.add_argument(
        "recipes",
        nargs="+",
        type=Path,
        metavar="RECIPE",
        help="recipe directory holding a PKGBUILD, or a PKGBUILD path",
    )
    parser.add_argument(
        "--backend",
        choices=BACKENDS,
        default=os.environ.get("DEVARIO_BUILD_BACKEND", "podman"),
        help="isolation backend (default: %(default)s)",
    )
    parser.add_argument(
        "--image",
        default=os.environ.get("DEVARIO_BUILD_IMAGE", DEFAULT_IMAGE),
        help="container image (default: %(default)s)",
    )
    parser.add_argument(
        "--container",
        default=os.environ.get("DEVARIO_BUILD_CONTAINER", DEFAULT_CONTAINER),
        help="container and volume set to use (default: %(default)s)",
    )
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=Path(os.environ.get("DEVARIO_BUILD_OUT", DEFAULT_OUT)),
        help="artifact root (default: %(default)s)",
    )
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument(
        "-c",
        "--check",
        dest="check",
        action="store_true",
        default=None,
        help="run the recipe's check() and install checkdepends",
    )
    checks.add_argument(
        "--no-check",
        dest="check",
        action="store_false",
        help="skip check()",
    )
    parser.add_argument(
        "-s",
        "--sync-deps",
        action="store_true",
        help="install missing build dependencies (container only)",
    )
    parser.add_argument(
        "-l",
        "--install",
        action="store_true",
        help="install the built packages into the container",
    )
    parser.add_argument(
        "--review-only",
        action="store_true",
        help="review PKGBUILD inputs and print JSON; no build",
    )
    parser.add_argument(
        "--accept-review",
        action="store_true",
        help="accept security findings: review first, then build pinned to the reviewed digest",
    )
    parser.add_argument(
        "--fresh",
        action="store_true",
        help="discard the container and its database volume first",
    )
    parser.add_argument(
        "--cleanup",
        action="store_true",
        help="remove the container, database and cache afterwards",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="print the commands without running them",
    )
    args = parser.parse_args(list(argv))

    if args.backend not in BACKENDS:
        fail_usage(f"unknown backend: {args.backend} (choose from {', '.join(BACKENDS)})")
    if args.review_only and args.install:
        fail_usage("--review-only does not build, so --install cannot apply")
    if args.review_only and args.sync_deps:
        fail_usage("--review-only does not resolve dependencies")
    if args.review_only and args.check is True:
        fail_usage("--review-only does not run check()")
    if args.review_only and args.accept_review:
        fail_usage("--review-only does not build, so --accept-review cannot apply")
    if args.backend == "nspawn" and args.install:
        fail_usage(
            "--install is unavailable with --backend nspawn: Shelly installs the "
            "exported archives through the host transaction",
        )

    out_root = args.out.expanduser().resolve()

    return Options(
        backend=args.backend,
        image=args.image,
        container=args.container,
        out_root=out_root,
        check=args.check,
        sync_deps=args.sync_deps,
        install=args.install,
        review_only=args.review_only,
        accept_review=args.accept_review,
        fresh=args.fresh,
        cleanup=args.cleanup,
        dry_run=args.dry_run,
        recipes=tuple(args.recipes),
    )


def resolve_recipes(paths: Sequence[Path]) -> list[Recipe]:
    """Turn recipe arguments into directories, rejecting colliding names."""
    recipes: list[Recipe] = []
    seen: dict[str, Path] = {}
    for raw in paths:
        path = raw.expanduser()
        pkgbuild = path / "PKGBUILD" if path.is_dir() else path
        if not pkgbuild.is_file():
            fail(f"no PKGBUILD at {pkgbuild}")
        directory = pkgbuild.parent.resolve()
        name = directory.name
        previous = seen.get(name)
        if previous is not None and previous != directory:
            fail(f"two recipes are named {name}: {previous} and {directory}")
        seen[name] = directory
        recipes.append(Recipe(directory=directory, name=name))
    return recipes


def shelly_arguments(
    options: Options,
    *,
    destination: str | None,
    isolated: bool,
    review_digest: str | None = None,
) -> list[str]:
    """Build the Shelly argument list for one recipe."""
    if options.review_only:
        return ["--aur-url", AUR_URL, "build", "--review-only", "--json"]
    arguments = ["--aur-url", AUR_URL, "build"]
    if isolated:
        arguments.append("--isolated")
    arguments.append("--no-confirm")
    if review_digest is not None:
        arguments += ["--review-digest", review_digest]
    if destination is not None:
        arguments += ["--package-destination", destination]
    if options.check is not None:
        arguments.append("--check" if options.check else "--no-check")
    if options.sync_deps and not isolated:
        arguments.append("--sync-deps")
    if options.install and not isolated:
        arguments.append("--install")
    return arguments


def volume_names(options: Options) -> tuple[str, str]:
    """Return the database and cache volume names for the container."""
    return f"{options.container}-db", f"{options.container}-cache"


def container_exists(options: Options) -> bool:
    """Report whether the build container exists, running or not."""
    return status(["podman", "container", "exists", options.container]) == 0


def volume_exists(volume: str) -> bool:
    """Report whether a named podman volume exists."""
    return status(["podman", "volume", "exists", volume]) == 0


def container_running(options: Options) -> bool:
    """Report whether the build container is running."""
    output = stdout(
        ["podman", "inspect", "--format", "{{.State.Running}}", options.container],
    )
    return output == "true"


def mounted_destinations(options: Options) -> set[str]:
    """Return the mount destinations of the build container."""
    template = "{{range .Mounts}}{{.Destination}} {{end}}"
    output = stdout(["podman", "inspect", "--format", template, options.container])
    return set(output.split())


def container_pids_limit(options: Options) -> str:
    """Return the pids limit the build container was created with."""
    return stdout(
        ["podman", "inspect", "--format", "{{.HostConfig.PidsLimit}}", options.container],
    )


def remove_container(options: Options) -> None:
    """Drop the build container and its volumes, ignoring absent ones."""
    database, cache = volume_names(options)
    execute(["podman", "rm", "-f", options.container], capture=True)
    execute(["podman", "volume", "rm", "-f", database, cache], capture=True)


def provision(options: Options) -> None:
    """Install the toolchain and the build account on first use."""
    database, _ = volume_names(options)
    log("first run: provisioning the build toolchain from the signed repositories")
    log(f"this installs the full closure (~1 GB, ~30 s) into volume {database}")
    result = execute(
        [
            "podman",
            "exec",
            "-i",
            options.container,
            "/usr/bin/bash",
            "-s",
            "--",
            BUILD_USER,
            str(BUILD_UID),
            str(BUILD_GID),
        ],
        stdin_text=PROVISION_SCRIPT,
    )
    if result.returncode != 0:
        fail(f"provisioning failed; inspect with: podman exec -it {options.container} sh")


def ensure_container(options: Options) -> None:
    """Create, start or provision the build container as needed."""
    database, cache = volume_names(options)
    exists = container_exists(options)
    if exists and options.fresh:
        log(f"discarding container {options.container} and volume {database}")
        execute(["podman", "rm", "-f", options.container], capture=True)
        execute(["podman", "volume", "rm", "-f", database], capture=True)
        exists = False

    if exists:
        required = {"/var/lib/shelly", "/var/cache/shelly"}
        if not required <= mounted_destinations(options):
            fail(
                f"container {options.container} does not mount /var/lib/shelly and "
                "/var/cache/shelly; rerun with --fresh or --container NAME",
            )
        limit = container_pids_limit(options)
        if limit != str(PIDS_LIMIT):
            fail(
                f"container {options.container} caps pids at {limit}, not {PIDS_LIMIT}; "
                "rerun with --fresh or --container NAME",
            )
        if not container_running(options):
            log(f"starting existing container {options.container}")
            checked(["podman", "start", options.container], f"start {options.container}")
    else:
        if status(["podman", "image", "exists", options.image]) != 0:
            log(f"pulling {options.image}")
            execute(["podman", "pull", options.image])
        for volume in (database, cache):
            if not volume_exists(volume):
                execute(["podman", "volume", "create", volume], capture=True)
        checked(
            [
                "podman",
                "run",
                "-d",
                "--name",
                options.container,
                "--volume",
                f"{database}:/var/lib/shelly",
                "--volume",
                f"{cache}:/var/cache/shelly",
                "--label",
                "devario.build-recipe=1",
                "--pids-limit",
                str(PIDS_LIMIT),
                options.image,
                "sleep",
                "infinity",
            ],
            f"create {options.container}",
        )

    if status(["podman", "exec", options.container, "test", "-e", PROVISION_MARKER]) != 0:
        provision(options)
    # A plain image root has /tmp 0755, so config.guess and friends fail.
    execute(
        ["podman", "exec", options.container, "sh", "-c", "test -k /tmp || chmod 1777 /tmp"],
        capture=True,
    )


def package_metadata(path: Path) -> str:
    """Return a short ``name version (arch)`` summary, if bsdtar can read it."""
    if which("bsdtar") is None:
        return ""
    result = execute(["bsdtar", "-xOf", str(path), ".PKGINFO"], capture=True)
    if result.returncode != 0:
        return ""

    fields: dict[str, str] = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition(" = ")
        if separator:
            fields.setdefault(key, value)

    parts: list[str] = []
    name = fields.get("pkgname")
    if name:
        version = fields.get("pkgver", "")
        arch = fields.get("arch") or fields.get("pkgarch") or "?"
        parts.append(f"{name} {version} ({arch})")
    if fields.get("packager") in {None, "", "Unknown Packager"}:
        parts.append("[packager unset]")
    return " ".join(parts) + " " if parts else ""


def artifact_line(path: Path) -> str:
    """Describe a built package for the run summary."""
    return f"{package_metadata(path)}{path.stat().st_size} bytes: {path}"


def collect_artifacts(options: Options, destination: Path) -> None:
    """Copy every package out of the container and describe it."""
    listing = stdout(
        [
            "podman",
            "exec",
            options.container,
            "find",
            "/out",
            "-maxdepth",
            "1",
            "-type",
            "f",
            "-name",
            "*.pkg.tar.*",
            "-printf",
            "%f\n",
        ],
    )
    names = [line for line in listing.splitlines() if line]
    if not names:
        fail(f"the build reported success but left no package in {destination}")
    destination.mkdir(parents=True, exist_ok=True)
    for name in names:
        target = destination / name
        target.unlink(missing_ok=True)
        result = execute(["podman", "cp", f"{options.container}:/out/{name}", f"{destination}/"])
        if result.returncode != 0:
            fail(f"could not copy {name} out of {options.container}")
        sys.stdout.write(f"package: {artifact_line(target)}\n")


def print_container_plan(
    options: Options,
    destination: Path,
    prepare: Sequence[Sequence[str]],
    review_command: Sequence[str],
    build_command: Callable[[str | None], Sequence[str]],
) -> None:
    """Print the container lane's commands without running them."""
    for command in prepare:
        print_command(command)
    if options.accept_review:
        print_command(review_command)
    print_command(build_command(DIGEST_PLACEHOLDER if options.accept_review else None))
    if not options.review_only:
        source = f"{options.container}:/out/PACKAGE"
        print_command(["podman", "cp", source, f"{destination}/"])


def import_source_keys(options: Options, recipe: Recipe) -> None:
    """Import the recipe's source-signing keys before Shelly gates on them."""
    for command in key_import_commands(options, recipe):
        result = execute(command, capture=True)
        if result.returncode != 0:
            # The key may already sit in the keyring; a real gap surfaces as a
            # declined import below.
            log(f"key import failed ({result.stderr.strip()}); continuing")


def log_container_failure(options: Options, build_dir: str, run: BuildRun) -> None:
    """Point at the kept build tree, and at -s when a tool was missing."""
    log(f"build failed; container {options.container} keeps {build_dir} for inspection")
    log(f"enter it with: podman exec -it {options.container} su - {BUILD_USER}")
    if run.missing_tool and not options.sync_deps:
        log("a build tool was missing; rerun with --sync-deps (-s)")


def build_in_container(options: Options, recipe: Recipe) -> int:
    """Build one recipe inside the container and collect its packages."""
    destination = options.out_root / recipe.name
    build_dir = f"/build/{recipe.name}"
    prefix = [
        "podman",
        "exec",
        "--user",
        BUILD_USER,
        "--workdir",
        build_dir,
        options.container,
    ]
    review_command = [
        *prefix,
        "shelly",
        "--aur-url",
        AUR_URL,
        "build",
        "--review-only",
        "--json",
        "PKGBUILD",
    ]

    def build_command(digest: str | None) -> list[str]:
        arguments = shelly_arguments(
            options, destination="/out", isolated=False, review_digest=digest
        )
        return [*prefix, "shelly", *arguments, "PKGBUILD"]

    prepare = [
        ["podman", "exec", options.container, "rm", "-rf", build_dir],
        ["podman", "cp", f"{recipe.directory}/.", f"{options.container}:{build_dir}"],
        *key_import_commands(options, recipe),
    ]
    if options.dry_run:
        print_container_plan(options, destination, prepare, review_command, build_command)
        return 0

    for command in prepare:
        execute(command, capture=True)
    execute(
        ["podman", "exec", options.container, "chown", "-R", f"{BUILD_UID}:{BUILD_GID}", build_dir],
        capture=True,
    )
    if options.review_only:
        result = execute(review_command)
        if result.returncode != 0:
            log(f"review failed; container {options.container} keeps {build_dir} for inspection")
        return result.returncode

    import_source_keys(options, recipe)

    clear_out = "find /out -mindepth 1 -maxdepth 1 -delete"
    execute(["podman", "exec", options.container, "sh", "-c", clear_out], capture=True)
    digest = review_digest(review_command) if options.accept_review else None
    run = execute_build(build_command(digest))
    if run.key_declined:
        fail_key_import_declined(recipe.name, recipe.directory, backend="podman")
    if run.returncode != 0:
        log_container_failure(options, build_dir, run)
        return run.returncode
    if run.cancelled:
        fail_review_declined(recipe.name)
    collect_artifacts(options, destination)
    return 0


def collect_nspawn_artifacts(destination: Path, before: set[Path]) -> None:
    """Describe the packages a host build added to the destination."""
    built = sorted(set(destination.glob("*.pkg.tar.*")) - before)
    if not built:
        fail(f"the build reported success but left no package in {destination}")
    for path in built:
        sys.stdout.write(f"package: {artifact_line(path)}\n")


def build_with_nspawn(options: Options, recipe: Recipe) -> int:
    """Build one recipe in a fresh host systemd-nspawn root."""
    destination = options.out_root / recipe.name
    pkgbuild = str(recipe.directory / "PKGBUILD")
    review_command = ["shelly", "--aur-url", AUR_URL, "build", "--review-only", "--json", pkgbuild]

    def build_command(digest: str | None) -> list[str]:
        arguments = shelly_arguments(
            options,
            destination=None if options.review_only else str(destination),
            isolated=not options.review_only,
            review_digest=digest,
        )
        return ["shelly", *arguments, pkgbuild]

    if options.dry_run:
        if options.accept_review:
            print_command(review_command, cwd=recipe.directory)
        print_command(
            build_command(DIGEST_PLACEHOLDER if options.accept_review else None),
            cwd=recipe.directory,
        )
        return 0

    if options.review_only:
        result = execute(review_command, cwd=recipe.directory)
        if result.returncode != 0:
            log(f"review failed for {recipe.name}")
        return result.returncode

    destination.mkdir(parents=True, exist_ok=True)
    before = set(destination.glob("*.pkg.tar.*"))
    digest = review_digest(review_command, cwd=recipe.directory) if options.accept_review else None
    run = execute_build(build_command(digest), cwd=recipe.directory)
    if run.key_declined:
        fail_key_import_declined(recipe.name, recipe.directory, backend="nspawn")
    if run.returncode != 0:
        log(f"build failed for {recipe.name}")
        return run.returncode
    if run.cancelled:
        fail_review_declined(recipe.name)

    collect_nspawn_artifacts(destination, before)
    return 0


def preflight_podman() -> None:
    """Check the container runtime before touching it."""
    require("podman")
    if os.geteuid() == 0:
        log("running rootful: artifacts and volumes will be owned by root")


def preflight_nspawn() -> None:
    """Check the host-side isolation requirements."""
    if os.geteuid() == 0:
        fail("run as the user who should own the artifacts; Shelly will not guess one for root")
    for tool in ("systemd-nspawn", "unshare"):
        require(tool)
    if not any(which(elevator) for elevator in ELEVATORS):
        fail(f"no invoking-user-preserving elevator ({', '.join(ELEVATORS)})")


@contextmanager
def build_lock(options: Options) -> Generator[None]:
    """Hold one build per container; parallel runs would share /build and /out."""
    runtime = os.environ.get("XDG_RUNTIME_DIR") or os.environ.get("TMPDIR") or tempfile.gettempdir()
    path = Path(runtime) / f"devario-build-recipe-{options.container}.lock"
    with path.open("w", encoding="utf-8") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            fail(f"another build holds {path}; wait or pass --container NAME")
        yield


@contextmanager
def cleanup_after_run(options: Options) -> Generator[None]:
    """Remove the container and both volumes when --cleanup was requested."""
    try:
        yield
    finally:
        if options.cleanup:
            log(f"removing container {options.container} and its volumes")
            remove_container(options)


def run_recipes(
    options: Options,
    recipes: Sequence[Recipe],
    build: Callable[[Options, Recipe], int],
) -> int:
    """Build each recipe in order, stopping at the first failure."""
    for recipe in recipes:
        log(f"{options.backend}: {recipe.name} ({recipe.directory})")
        code = build(options, recipe)
        if code != 0:
            return code
    if not options.dry_run and not options.review_only:
        log(f"artifacts under {options.out_root}")
    return 0


def run_podman(options: Options, recipes: Sequence[Recipe]) -> int:
    """Run the container lane, or print its plan under --dry-run."""
    if options.dry_run:
        return run_recipes(options, recipes, build_in_container)
    preflight_podman()
    with build_lock(options), cleanup_after_run(options):
        ensure_container(options)
        return run_recipes(options, recipes, build_in_container)


def run_nspawn(options: Options, recipes: Sequence[Recipe]) -> int:
    """Run the host isolation lane, or print its plan under --dry-run."""
    if options.fresh:
        log("nspawn roots are always fresh; --fresh has no effect")
    if options.sync_deps:
        log("--sync-deps is ignored with nspawn: the isolated root provisions its own dependencies")
    if options.dry_run:
        return run_recipes(options, recipes, build_with_nspawn)
    preflight_nspawn()
    return run_recipes(options, recipes, build_with_nspawn)


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command line and return the process exit status."""
    arguments = sys.argv[1:] if argv is None else list(argv)
    try:
        options = parse_args(arguments)
        recipes = resolve_recipes(options.recipes)
        if options.backend == "nspawn":
            return run_nspawn(options, recipes)
        return run_podman(options, recipes)
    except UsageError as error:
        sys.stderr.write(f"{PROG}: {error}\nTry '{PROG} --help'.\n")
        return 2
    except BuildError as error:
        log(str(error))
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
