# AGENTS.md

## Shelly: .SRCINFO and source checksums

Run from the package directory (the one holding `PKGBUILD`).

- `shelly build --updpkgsums PKGBUILD` — rewrites source checksums in `PKGBUILD`
  **and** the adjacent `.SRCINFO` in place. Use after editing any `source=()` file.
- `shelly build --makesrcinfo PKGBUILD` — prints SRCINFO to **stdout only**; it does
  not write the adjacent `.SRCINFO`. To update the file, redirect:
  `shelly build --makesrcinfo PKGBUILD >.SRCINFO`. Use after metadata-only edits
  (depends/makedepends/pkgver/…) with no source change.

Both prompt for confirmation and default to No; `--no-confirm` answers No and
cancels, so pipe `y`:
`printf 'y\n' | shelly build --makesrcinfo PKGBUILD >.SRCINFO`

## Local isolated builds

`scripts/build_recipe.py <recipe>...` compiles recipes away from the host: a
rootless podman container from `ghcr.io/seafoam-labs/devario:base`, which the
script provisions once from the signed repositories (~1 GB) and reuses.
Artifacts land outside the checkout (`/var/tmp/devario-recipe-out/<recipe>` by
default), so no `src/`, `pkg/` or archives appear in the repository.
`--review-only`, `--check`, `--sync-deps`, `--install`, `--fresh`, `--cleanup`
and `--dry-run` cover the usual loops. `--backend nspawn` uses host
`shelly build --isolated` instead and needs an interactive sudo, doas, run0 or
pkexec elevator; `--install` is refused there, and the container lane cannot
run `--isolated` or dependency plans at all.

The script is a PEP 723 script, so `./scripts/build_recipe.py` uses `uv` and
`python3 scripts/build_recipe.py` needs nothing. `ruff check .` and
`ty check scripts/build_recipe.py tests/test_build_recipe.py` verify it; both
read `pyproject.toml`.

## Source archives: never leave them in the repository

Downloaded source archives (`.run`, `.tar.xz`, `.tar.gz`, …) and their extracted
trees must **never** be left in the repository, even when covered by
`.gitignore`. Upload/publish tooling does not respect `.gitignore` and large
archives (e.g. the ~525 MB NVIDIA `.run`) exceed upload limits.

- Download archives to a scratch location outside the repository, or delete
  them (and any extracted trees) as soon as verification/checksum work is done.
- Recipes fetch sources from their `source=()` URLs at build time; pinned
  checksums in `PKGBUILD`/`.SRCINFO` are all that needs to persist.
- Before finishing a task, check the package directory for leftover archives
  and extracted source trees and remove them.
