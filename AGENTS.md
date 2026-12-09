# AGENTS.md

## Shelly: .SRCINFO and source checksums

Run from the package directory. `--updpkgsums` and `--makesrcinfo` prompt
(default No); pipe `y` to accept. Builds never read stdin under `--no-confirm`:
their security prompt is answered No with exit 0 — accept via
`scripts/build_recipe.py --accept-review` or `shelly build --review-digest`.
The source-signing key prompt is answered No with exit 1 instead;
`build_recipe.py` avoids it by importing the recipe's shipped
`<fingerprint>.asc` keys (under `keys/pgp/` or the recipe root) into the build
user's keyring and receiving unshipped fingerprints with
`shelly keyring recv --user` before every build.

- `shelly build --updpkgsums PKGBUILD` rewrites source checksums in `PKGBUILD`
  **and** the adjacent `.SRCINFO` in place. Use after editing any `source=()` file.
- `shelly build --makesrcinfo PKGBUILD` prints SRCINFO to **stdout only**; it does
  not write the adjacent `.SRCINFO`. Use after metadata-only edits
  (depends/makedepends/pkgver/…) with no source change, and redirect to update the
  file: `printf 'y\n' | shelly build --makesrcinfo PKGBUILD >.SRCINFO`

## Local isolated builds

`scripts/build_recipe.py <recipe>...` compiles recipes away from the host, in a
rootless podman container from `ghcr.io/seafoam-labs/devario:base`. The script
provisions that image once from the signed repositories (~1 GB) and reuses it.
Artifacts land outside the checkout (`/var/tmp/devario-recipe-out/<recipe>` by
default), so no `src/`, `pkg/` or archives appear in the repository.

- Usual loops: `--review-only`, `--check`, `--sync-deps`, `--install`, `--fresh`,
  `--cleanup` and `--dry-run`.
- Recipes with security findings are declined unless `--accept-review` (reviews
  first, pins the build to the reviewed digest); inspect with `--review-only`.
- Build deps don't persist between runs: pass `-s` whenever tools beyond the
  base are needed (meson, vala, …).
- `--backend nspawn` uses host `shelly build --isolated` instead and needs an
  interactive sudo, doas, run0 or pkexec elevator. `--install` is refused there.
- The container backend cannot run `--isolated` or dependency plans at all.

`./scripts/build_recipe.py` uses `uv` through its PEP 723 header, and
`python3 scripts/build_recipe.py` needs nothing. Verify repository tooling with
`just check` (ruff, ruff format, ty, pytest) and `just test`; the raw fallback is
`ruff check .`, `ruff format --check .`, `ty check .` and
`uvx --python 3.14 pytest==9.2.0 -q`. All of them read `pyproject.toml`.

## Script standards (scripts/ and tests/)

- Scope: `ruff` and `ty` use explicit `include`/`src.include` for `scripts/` and
  `tests/` only, so `devario-*` package directories are invisible on purpose.
  Verify with `ruff check . --show-files`. Package scripts, `.install` hooks and
  extensionless executables are a separate, explicitly approved migration;
  `.shellcheckrc` and the shell section of `.editorconfig` record its policy but
  no gate enforces it yet.
- Python floor is **3.14** everywhere: ruff `target-version`, ty `python-version`,
  `build_recipe.py`'s PEP 723 `requires-python`, and the pytest command in the
  `justfile`. Tools come from the host environment (no `.mise.toml`); the pytest
  pin lives once in the `justfile`, the prek pin in `.pre-commit-config.yaml`.
- `scripts/build_recipe.py` is the reference for new standalone tooling: uv
  shebang (`#!/usr/bin/env -S uv run --script`), PEP 723 block (even with
  `dependencies = []` — the block is uv's execution contract), SPDX, module
  docstring, typed functions, `main()`/`SystemExit`. A zero-dependency helper
  meant for plain `python3` (e.g. `scripts/import_arch_binary.py`, which must run
  on the Remora host without uv) uses `#!/usr/bin/env python3` instead. Prefer
  `pathlib` and `subprocess.run(..., check=True)`; avoid `shell=True`.
- Tests are plain pytest: `test_*.py` names, `assert`/`pytest.raises`, fixtures
  and `tmp_path`, `@pytest.mark.parametrize` instead of subtests. No `unittest`,
  no shebangs or executable bits on test files. Keep environment-gated skips and
  their messages; the suite's expected shape is 272 passed, 7 skipped (six
  reflector-archive skips, one PackageKit-source skip). No coverage threshold.
- `ty` resolves `import pytest` from `.venv`, not from the uvx environment;
  `just venv` (a `just check` dependency) provisions it with the same pytest pin.
- Repository-authored files carry an SPDX identifier near the top; never add a
  Devario SPDX header to upstream-derived code. No `# noqa` or
  `# shellcheck disable` without a recorded reason.
- Shell policy for the future package-script work: 2-space indentation
  (`shfmt -i 2 -ci -sr`, carried by `.editorconfig`), strict mode in standalone
  scripts only (never in sourced fragments), `shellcheck --severity=warning`,
  `.zsh` excluded from shellcheck/shfmt and validated with `zsh -n`.
- Git hooks: `prek install` enables `.pre-commit-config.yaml` (file hygiene plus
  host ruff/ruff-format/ty). No CI, shellcheck/shfmt hooks or package-file
  coverage yet.

## Source archives: never leave them in the repository

Downloaded source archives (`.run`, `.tar.xz`, `.tar.gz`, …) and their extracted
trees must **never** be left in the repository, even when covered by
`.gitignore`. Upload/publish tooling does not respect `.gitignore`, and large
archives (e.g. the ~525 MB NVIDIA `.run`) exceed upload limits.

- Download to a scratch location outside the repository, or delete archives and
  extracted trees as soon as verification/checksum work is done.
- Recipes fetch sources from their `source=()` URLs at build time, so pinned
  checksums in `PKGBUILD`/`.SRCINFO` are all that needs to persist.
- Before finishing a task, check the package directory for leftover archives and
  extracted trees, and remove them.

## Currently published packages

For information about currently published packages, use the anonymous read-only
JSON API described by <https://repo.seafoam-labs.org/openapi/v1.json> (OpenAPI
3.1) instead of scraping the HTML pages.

- `GET /api/v1/repositories` lists repository ids, architectures, signing key
  fingerprint and `isDefault`. The default repository's id is `default`.
- `GET /api/v1/packages` searches the catalog with `q`, `repository`, `arch`,
  `name`, `group`, `signed` and `sort`. It is unbounded, so filter it.
- `GET /api/v1/repositories/{repository}/packages/{arch}/{name}` returns the
  full entry with dependencies and file list. `GET /api/v1/packages/{arch}/{name}`
  only checks the default repository.
- Requests are limited to 60 per minute per address; on `429`, wait for
  `Retry-After`.
- Build download links from each row's `downloadUrl`, not from `architecture`: an
  `any` package's directory is its `repoArchitecture`.
