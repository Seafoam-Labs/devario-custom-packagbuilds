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

## Recipe metadata files are never needed

`DEVARIO-UPSTREAM.json`, `REUSE.toml` and `.nvchecker.toml` are **never**
needed. Do not create them for new or updated recipes. A recipe directory
only needs its `PKGBUILD`, the generated `.SRCINFO`, and files the PKGBUILD
itself references (patches, install scriptlets, `keys/pgp/`, …). Copies in
older recipes are legacy; do not reproduce them in new work.

## Local isolated builds

`scripts/build_recipe.py <recipe>...` compiles recipes away from the host, in a
rootless podman container from `ghcr.io/seafoam-labs/devario:base`. The script
provisions that image once from the signed repositories (~1 GB) and reuses it.
Artifacts land outside the checkout (`/var/tmp/devario-recipe-out/<recipe>` by
default), so no `src/`, `pkg/` or archives appear in the repository.

Full builds are not required to complete a recipe change: verify with the
repository checks (`just check` / `just test`) and `--review-only` instead, and
leave the compile and publish to the build cascade.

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

- New standalone tooling follows `scripts/build_recipe.py` (uv shebang, PEP 723
  block, SPDX header, typed functions). Helpers meant for plain `python3` use
  `#!/usr/bin/env python3` instead.
- Tests are plain pytest (`test_*.py`, `assert`, `tmp_path`, `parametrize`); no `unittest`.
- Repository-authored files carry an SPDX identifier; never add a Devario SPDX
  header to upstream-derived code.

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
