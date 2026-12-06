# FreeToken

`freetoken` packages [FreeToken](https://github.com/FlashML-org/FreeToken), an
edge-native Mixture-of-Experts serving engine that runs frontier open-weight
MoE models (DeepSeek-V4-Flash, Qwen4-35B-A3B, GLM-5.2, Inkling 2 Mini, …) on
consumer NVIDIA GPUs, with OpenAI- and Anthropic-compatible APIs. The CLI is
upstream's `ft`.

FreeToken's runtime stack — torch 2.14 (cu130), triton, transformers 5.18,
flashinfer, sglang-kernel — is not packaged for system Python, and upstream
itself installs into a managed per-user venv with `uv` (`install.sh`). Like
the `polystrata` recipe, this package therefore ships the engine under `/opt`
plus a launcher that sets up the venv on the first run. Nothing is compiled:
the engine is upstream's **prebuilt release wheels** (the cp312 runtime wheel
and the CUDA 13 kernel-cache wheel), so no CUDA toolkit is needed to install
or run the common kernel paths.

## What the package installs

```
/opt/freetoken/dist                freetoken-<ver>-cp312-…whl + freetoken_kernel_cache-<ver>+cu130-…whl
/usr/bin/ft                        launcher -> ~/.freetoken/venv, then the real ft CLI
/usr/bin/freetoken                 symlink to ft
/usr/share/licenses/freetoken/     Apache-2.0 LICENSE (extracted from the wheel)
```

## First run

`ft` (or `freetoken`) sets up if needed and then runs the CLI; later runs just
run it. Setup needs the network and several GiB of disk: the venv pulls torch
cu130 from the PyTorch index, flashinfer's prebuilt cubin/jit-cache wheels
(~2 GiB) from the flashinfer index, and the remaining dependencies from PyPI.
The venv is pinned to Python 3.12 (upstream's default, matching the bundled
cp312 wheel); `uv` downloads a managed CPython 3.12 when the system Python is
newer.

| Dependency        | Role                                                          |
|-------------------|---------------------------------------------------------------|
| `python`, `uv`    | the private venv and its package resolution                   |
| `nvidia-utils` (opt) | NVIDIA driver (`libcuda.so`) for GPU inference             |
| `cuda` (opt)      | `nvcc` for JIT kernel variants the prebuilt caches don't cover |

The launcher mirrors upstream `install.sh`:

- `FREETOKEN_HOME` moves the install root (default `~/.freetoken`, the venv
  lives at `$FREETOKEN_HOME/venv`).
- A version stamp (`$FREETOKEN_HOME/.devario-version`) triggers a fresh venv
  after package upgrades, so a new release never inherits a stale torch.
- Setup writes `FREETOKEN_HOME` to
  `~/.config/environment.d/50-freetoken.conf` so FreeToken Desktop can
  discover the engine (same wiring as upstream).
- The flashinfer trio (`flashinfer-python`, `-cubin`, `-jit-cache`) is pinned
  to one version (`_flashinfer` in the PKGBUILD); upstream requires them to
  match.

Usage after setup, e.g.:

```sh
ft serve --model <path-or-hf-id> --port 1919
```

## Build and install

From this directory:

```sh
shelly build --reviewed ./PKGBUILD
shelly install standard ./freetoken-*.pkg.tar.zst
```

The build downloads the two release wheels (~87 MB) and installs them as
data; the heavy network work happens on the user's first `ft` run.

## Updating

1. Bump `pkgver` to the new upstream tag (without the `v`), reset `pkgrel`,
   and check `_flashinfer` against the new tag's `install.sh` /
   `pyproject.toml` (`fi` extra).
2. Re-hash the sources: `printf 'y\n' | shelly build --updpkgsums PKGBUILD`
   rewrites `sha256sums` in `PKGBUILD` and `.SRCINFO` (it downloads the
   wheels; keep them out of the repository — Shelly caches them elsewhere).
   `freetoken.sh` needs no change — its version stamp and wheel names come
   from `@@PKGVER@@`/`@@PKGREL@@`/`@@FLASHINFER@@` in `prepare()`.
3. If the wheel file names changed (Python tag, CUDA suffix), update the
   `source=()` entries and the matching paths in `freetoken.sh` together.

Sources: [FreeToken v0.2.4 release](https://github.com/FlashML-org/FreeToken/releases/tag/v0.2.4),
[upstream install.sh](https://github.com/FlashML-org/FreeToken/blob/v0.2.4/install.sh),
[install docs](https://github.com/FlashML-org/FreeToken/blob/v0.2.4/docs/install.md).
Upstream is Apache-2.0; the recipe files are 0BSD (see `REUSE.toml`).
