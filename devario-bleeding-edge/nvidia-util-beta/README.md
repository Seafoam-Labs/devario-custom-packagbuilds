# NVIDIA driver stack for Devario (beta)

Bleeding-edge **beta variant** of the Devario NVIDIA stack for x86_64
(`621.73.03-1`), tracking the latest NVIDIA beta driver (currently the
Vulkan developer beta). It is copied from
the `devario-core` `nvidia-utils` recipe with an additional experimental
explicit-sync semaphore-surface kernel patch (see below).
It is renamed 580xx-style so it installs as a drop-in alternative to the
regular driver while satisfying the same dependencies. It produces four
packages:

- `nvidia-util-beta` — userspace driver, firmware, utilities, X driver, and
  Vulkan/EGL/OpenCL-adjacent payload, including the 32-bit driver libraries.
  Provides `nvidia-utils=621.73.03`, `lib32-nvidia-utils=621.73.03`,
  `vulkan-driver`, `opengl-driver`, `nvidia-libgl`, `lib32-vulkan-driver`,
  `lib32-opengl-driver`, `lib32-nvidia-libgl`; conflicts with `nvidia-utils`.
- `opencl-nvidia-beta` — OpenCL implementation and ICD manifest. Provides
  `opencl-nvidia=621.73.03`, `opencl-driver`; conflicts with `opencl-nvidia`.
- `lib32-opencl-nvidia-beta` — 32-bit OpenCL implementation. Provides
  `lib32-opencl-nvidia=621.73.03`, `lib32-opencl-driver`; conflicts with
  `lib32-opencl-nvidia`.
- `nvidia-open-dkms-beta` — open kernel-module sources for DKMS, carrying the
  safety-net patch. Provides `nvidia-open-dkms=621.73.03`, `nvidia-open`,
  `nvidia-dkms`, `NVIDIA-MODULE`; conflicts with the regular kernel-module
  packages. Depends on the concrete `nvidia-util-beta=621.73.03` so the
  matching patched userspace is always pulled in.

Because every split conflicts with its regular counterpart, the beta variant
**displaces** the production stack rather than installing alongside it (both
own the same driver files). Dependents that require `nvidia-utils`,
`opencl-nvidia`, `nvidia-open-dkms`, etc. resolve transparently through the
versioned provides, exactly like `devario-libs/nvidia-580xx-utils`.

This stack was formerly named `nvidia-util-test` (the explicit-sync test
fix). Every split now `conflicts` with and `replaces` its old `-test`
counterpart, so published test installs upgrade to the beta names in place.

## Publishing

Publish all four outputs together into `devario-bleeding-edge` only. This is
a beta track, not a promotion: do **not** publish it into `devario-core` or
remove the regular `nvidia-utils` stack. Users opt in by installing
`nvidia-util-beta` (which conflicts with and displaces `nvidia-utils`) and
revert by reinstalling the regular packages. The `1:580xx` legacy-branch
packages in `devario-libs` are unaffected.

## Upstream

`621.73.03` is the latest NVIDIA Linux x86_64 beta driver: the Vulkan 1.4
developer beta published 2026-12-04 on
<https://developer.nvidia.com/vulkan-driver>. It is newer than the
`620.85.02` release on the XFree86 mirror and the `620.73.04` production
branch still shipped by `devario-core` (and still listed as the recommended
release in NVIDIA's `latest.txt`). Vulkan beta releases focus on experimental
Vulkan features and bug fixes and may lack other fixes found in general
release drivers. Sources:

- <https://developer.nvidia.com/downloads/assets/gameworks/downloads/secure/Vulkan_Beta_Drivers/NVIDIA-Linux-x86_64-621.73.03.run>
- <https://github.com/NVIDIA/open-gpu-kernel-modules/archive/refs/tags/621.73.03.tar.gz>

NVIDIA does not publish a `NVIDIA-kernel-module-source` tarball for Vulkan
beta versions, so the kernel modules come from the matching
`open-gpu-kernel-modules` GitHub release tag (same tree layout). Both
archives are pinned by SHA-512 in the PKGBUILD. The `.run` archive is
extracted with `--extract-only`; `nvidia-installer` is never executed.

When a newer beta appears on the Vulkan driver page (or a newer general
release beta on <https://download.nvidia.com/XFree86/Linux-x86_64/>), bump
`pkgver`, reset `pkgrel` to 1, refresh the checksums, and re-check that the
local patches still apply to the matching kernel-module tree.

## Packaging changes from 615

- Adds `libnvidia-wayland-client`, which the 620+ userspace uses for
  `nvidia-settings` on Wayland.
- Adds the NGX payload introduced with 620:
  `libnvidia-ngx-builtin-dlssd.so.310.9.0` and
  `ngx-builtins/nvngx_dlssd.dll` (still `310.9.0` in 621.73.03).
- Installs `supported-gpus/supported-gpus.json` under
  `/usr/share/doc/nvidia/`, which Devario's NVIDIA target helper reads for
  hardware selection.
- Keeps `NVreg_UseKernelSuspendNotifiers=1`, `/var/tmp` video-memory
  preservation, nouveau/nova blacklisting, and the existing suspend/hibernate
  service cleanup script.

## Linux 7.3 patch (dropped in 620.85.02)

`fix-runtime-D3-620.patch` wrapped the `filp_open()` in
`nv_get_pci_sysfs_config()` with `scoped_with_init_fs()` for Linux 7.3.
620.85.02 removed that sysfs config-file path entirely (PCI config space is
now read through the kernel's `pci_read_config_*` APIs), and upstream added
`current->fs == NULL` guards to the remaining `filp_open()` call sites, so
the patch no longer has a target and was dropped.

A fresh DKMS compile of all five modules against the Devario kernel headers
is required before publication.

## Build

From this directory:

```sh
shelly build --review-only --json PKGBUILD
shelly build --reviewed --nosign PKGBUILD
```

The same build includes the 32-bit libraries and the OpenCL split package.

Shelly review reports a dynamic-command warning for the DKMS module index
arithmetic; it is intentional, indexing the five DKMS module entries.
`nvidia-util-beta.install` compares the previously installed driver version
with `systemd-analyze compare-versions`, since Devario does not ship
`vercmp`.

Regenerate metadata after recipe changes:

```sh
yes | shelly build --makesrcinfo PKGBUILD > .SRCINFO
```

An isolated build still needs the worker's `devario-core` and `devario-libs`
repositories available so its dependency closure can resolve `libglvnd`,
`egl-wayland`, `egl-wayland2`, `egl-gbm`, `egl-x11`, and `lib32-*` packages.

## Validation

- `621.73.03` is a version bump to the Vulkan developer beta (`pkgrel`
  reset to 1). Both source archives were downloaded and pinned by SHA-512
  with Shelly, the remaining local patches apply cleanly to the
  621.73.03 kernel-module tree (`patch -Np1 --dry-run`), and every file
  the recipe installs is present in the extracted `.run` (64-bit and
  32-bit); the NGX DLSSD payload is still `310.9.0`. A fresh build and
  DKMS compile against the Devario kernel headers are still required
  before publication.
- Both 64-bit and 32-bit archives contain the expected versioned libraries,
  firmware, ICD manifests, and NGX payload; SONAME links resolve inside the
  staged package.
- `nvidia-open-dkms-beta` carries the patched source tree and a complete
  `dkms.conf` declaring all five modules with `kernel-open` build locations.
- Package versions match each other and the exact `nvidia-util-beta=621.73.03`
  dependency used by DKMS; the bundled multilib payload shares its version.

## Explicit-sync semaphore-surface fixes (bleeding-edge)

The kernel-source patches target the NVIDIA Wayland explicit-sync
periodic freeze / slab leak tracked in
[NVIDIA/open-gpu-kernel-modules#1331](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1331).
They apply to the `open-gpu-kernel-modules-621.73.03` tree with
`patch -Np1` and are carried by the `nvidia-open-dkms-beta` split package. They are
the kernel-side counterpart of the `__NV_DISABLE_EXPLICIT_SYNC=1` /
`WLR_RENDER_NO_EXPLICIT_SYNC=1` workarounds.

- The `ALREADY_SIGNALLED` callback leak fix
  (`fix-semsurf-already-signalled-leak.patch`, freeing the
  `NvKmsKapiSemaphoreSurfaceCallback` in
  `nvKmsKapiRegisterSemaphoreSurfaceCallback()`,
  `src/nvidia-modeset/kapi/src/nvkms-kapi-sync.c`) **landed upstream in
  620.85.02** and is also present in the 621.73.03 Vulkan beta tree
  (verified), so the local patch was dropped.
- `fix-semsurf-fence-poll-safety-net.patch` — **EXPERIMENTAL, unverified on
  hardware.** Bounds the missed-callback stall in
  `kernel-open/nvidia-drm/nvidia-drm-fence.c`: the semsurf fence context keeps a
  single in-flight RM callback slot and assumes a non-unregisterable callback
  will fire and free itself; orphaned waiters break that assumption and stall a
  fence until its <=5s timeout (`NV_DRM_SEMAPHORE_SURFACE_FENCE_MAX_TIMEOUT_MS`).
  The patch re-arms the context timer to a 16ms safety-net poll
  (`NV_DRM_SEMAPHORE_SURFACE_FENCE_POLL_MS`) while fences are pending so
  `__nv_drm_semsurf_ctx_process_completed()` signals reached fences even when the
  RM callback is missed. It does not change callback ownership and does not
  reclaim orphaned waiters (the deeper upstream fix is multi-handle tracking).
  Build and test on the affected hardware before relying on it; the poll adds a
  periodic wakeup while a fence is outstanding.

Validation so far: the remaining patches apply cleanly to the 621.73.03 kernel
source tree (`patch -Np1 --dry-run`), the PKGBUILD passes `bash -n`, and
`.SRCINFO` was regenerated with Shelly. A full `shelly build` plus DKMS compile
against the Devario kernel headers and a hardware freeze/leak regression are
still required before promotion.