# Project Maya

MayaEngine by Peasant Smith / Project Maya - <https://github.com/mw00/MayaEngine>

This package ships upstream version 2.0.3 at tag `v2.0.3`, its source, bundled
Python wheels, and the `project-maya` launcher (`setup-maya` is an alias for
setup). It is a source/setup package: building this package does not compile GPU
engines. MayaEngine v2 verifies a signed release index and downloads prebuilt
`maya-core` and backend packs during per-user setup. Model weights are downloaded
or imported separately.

Build and install with Shelly:

```sh
shelly build ./PKGBUILD
shelly install standard ./project-maya-*.pkg.tar.zst
```

Add `--sync-deps` to the build command if dependencies are missing. Install the
GPU backend separately. For NVIDIA, install `cuda` and the appropriate NVIDIA
driver; CUDA 13 supports RTX 20 and newer, while V100/Pascal need CUDA 12. AMD
support needs ROCm 7, including HIP, hipBLAS, hipBLASLt and the ROCm compiler for
source builds. Consult upstream's `docs/AMD_MAYA.md` for supported cards.

Run as your normal user:

```sh
project-maya --version
setup-maya
project-maya launch
# Equivalent setup and launch commands:
project-maya setup
project-maya
# AMD:
setup-maya --backend hip
```

The browser dashboard defaults to <http://127.0.0.1:8080>. Setup and launch are
separate steps. Setup needs network access for the signed runtime index and
backend packs, plus substantial free disk space for runtimes and model weights.
Model files range from roughly 26 GB to several hundred GB, depending on the
selected model and quant.

The writable source tree defaults to
`${XDG_DATA_HOME:-~/.local/share}/project-maya`. The launcher sets `MAYA_DATA_DIR`
to that tree unless one is already configured, so runtime configuration, caches,
logs and models stay there by default. Set `MAYA_DATA_DIR` to use a separate
runtime data root. Set `PROJECT_MAYA_HOME` to an absolute path before launching
to use another source tree. Relative command-line paths are resolved from that
source tree; use absolute paths for existing model folders or configuration
files.

Upgrade through Shelly. On the next launch after the pinned release tag or
`pkgrel` changes, the launcher refreshes upstream files in the writable tree while
retaining generated configuration, models and builds. Stop Maya before upgrading.
MayaEngine v2 can import legacy v1 configurations non-destructively; retired
models remain available only in the archived v1.2.48 release.

## Local source-build engine patch

This package carries `maya-qwen4moe-runtime-margin.patch`, re-anchored to
`maya-core/src/exec/blocks/q4_dev_backend.cpp` in upstream v2.0.2 and applied in
`prepare()` to the shipped source tarball:

- The memory plan's runtime margin grows from 64 MiB to 2 GiB, covering the driver overhead measured beside the
  plan's allocations (~1.4 GiB on CUDA 13.5 / driver 621 / RTX 5090 at a 256K context). The same margin stands
  in every per-device estimate (`dev_need`, `dev_base_fixed`, `chunk_from_sizes`), so the split and chunk
  checks agree with the plan; 64 MiB left the last big buffers past the device's free memory
  (`q4g_ctx: out of memory before READY`).

The patch is context-based and anchors on the margin lines quoted above; confirm
it still applies to the `v2.0.3` tree during the build (upstream may have
recounted the margin itself, in which case the hunk must be re-anchored or
dropped) before the patched tarball is shipped.

Normal v2 setup uses signed prebuilt packs with upstream's own hardware-adaptive
runtime margins. The local patch affects optional engines built from the shipped
source tree; it is not a patch to the downloaded prebuilt binaries.

The v1 fixes this package carried for ignored `--gpus`, `--reserve-gb` and
`--layer-split` flags and the per-expert-slot upload over-commit landed upstream
and are no longer carried.

The tag file stamps `pkgrel`, so an upgrade re-extracts the patched tree into the
writable workspace. `MAYA_Q4_GPU_VRAM_MIB` still caps the backend's VRAM budget
if you want one.

Upstream source and instructions:
<https://github.com/mw00/MayaEngine/tree/v2.0.3>.
