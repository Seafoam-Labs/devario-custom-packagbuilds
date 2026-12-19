# Project Maya

Qwen4 engine by Peasant Smith / Project Maya - <https://github.com/mw00/project-maya>

This package ships upstream version 1.2.30 at tag
`v1.2.30`, its source, bundled Python wheels,
and the `project-maya` launcher (`setup-maya` is an alias).
It is a source/setup package: GPU engines are compiled by upstream's setup for
your hardware on first use, not while building this package. Model weights are
downloaded separately after upstream's prompts.

Build and install with Shelly:

```sh
shelly build ./PKGBUILD --reviewed
shelly install standard ./project-maya-*.pkg.tar.zst
```

Add `--sync-deps` to the build command if dependencies are missing. Install the
GPU backend separately. For NVIDIA, install `cuda` and the appropriate NVIDIA
driver; CUDA 13 supports RTX 20 and newer, while V100/Pascal need CUDA 12.
AMD support needs ROCm 7, including HIP, hipBLAS, hipBLASLt and the
ROCm compiler. Consult upstream's `docs/AMD_MAYA.md` for supported cards.

Run as your normal user:

```sh
project-maya --help
project-maya --check
project-maya
# AMD:
project-maya --backend hip
```

The browser dashboard defaults to <http://127.0.0.1:8080>. Setup creates a private
Python environment, downloads Python dependencies and the pinned llama.cpp
source, compiles the engines, and offers model downloads. It needs network
access, substantial free disk space, and a supported GPU. Model files range from
roughly 95 GB to several hundred GB, depending on the selected model.

The writable tree defaults to `${XDG_DATA_HOME:-~/.local/share}/project-maya`.
Set `PROJECT_MAYA_HOME` to an absolute path before launching to use another disk.
Upstream keeps its environment, builds, logs and generated configurations there;
its setup lets you select a separate model folder. Relative command-line paths
are resolved from that tree, matching upstream's launcher; use absolute paths
for existing model folders or configuration files.

Upgrade through Shelly. On the next launch after the pinned release tag changes, the
launcher refreshes upstream files in the writable tree while retaining generated
configuration, models and builds. Edits to upstream source files are overwritten.
Stop Maya before upgrading. Removing the package leaves user data intact.

## Local engine patch

This package carries `maya-qwen4moe-runtime-margin.patch`, written against the
memory-plan margin sites of upstream v1.2.16 and applied unchanged to the shipped
v1.2.30 source tarball in `prepare()` (the launcher unpacks it into the writable
tree and compiles there):

- The memory plan's runtime margin grows from 64 MiB to 2 GiB, covering the driver overhead measured beside the
  plan's allocations (~1.4 GiB on CUDA 13.5 / driver 621 / RTX 5090 at a 256K context). The same margin stands
  in every per-device estimate (`dev_need`, `dev_base_fixed`, `chunk_from_sizes`), so the split and chunk
  checks agree with the plan; 64 MiB left the last big buffers past the device's free memory
  (`q4g_ctx: out of memory before READY`).

The patch is context-based and anchors on the margin lines quoted above; confirm
it still applies to the `v1.2.30` tree during the build (upstream may have
recounted the margin itself, in which case the hunk must be re-anchored or
dropped) before the patched tarball is shipped.

The fixes this package carried against v1.2.0 for the ignored `--gpus`, `--reserve-gb` and `--layer-split`
flags and the per-expert-slot upload over-commit landed upstream since (v1.2.1's #1559 fix; the slab-packed
weight upload) and are no longer carried.

The tag file stamps `pkgrel`, so an upgrade re-extracts the patched tree into the writable workspace; setup
rebuilds the engine when the source hash changes. `MAYA_Q4_GPU_VRAM_MIB` still caps the backend's VRAM budget
if you want one, but the out-of-the-box start no longer needs it.

Upstream source and instructions:
<https://github.com/mw00/project-maya/tree/v1.2.30>.
