# NVIDIA driver stack for Devario (explicit-sync test fix)

Bleeding-edge **test variant** of the Devario NVIDIA stack for x86_64
(`620.73.04-1`), copied from the `devario-core` `nvidia-utils` recipe with
two additional explicit-sync semaphore-surface kernel patches (see below).
It is renamed 580xx-style so it installs as a drop-in alternative to the
regular driver while satisfying the same dependencies. It produces four
packages:

- `nvidia-util-test` — userspace driver, firmware, utilities, X driver, and
  Vulkan/EGL/OpenCL-adjacent payload, including the 32-bit driver libraries.
  Provides `nvidia-utils=620.73.04`, `lib32-nvidia-utils=620.73.04`,
  `vulkan-driver`, `opengl-driver`, `nvidia-libgl`, `lib32-vulkan-driver`,
  `lib32-opengl-driver`, `lib32-nvidia-libgl`; conflicts with `nvidia-utils`.
- `opencl-nvidia-test` — OpenCL implementation and ICD manifest. Provides
  `opencl-nvidia=620.73.04`, `opencl-driver`; conflicts with `opencl-nvidia`.
- `lib32-opencl-nvidia-test` — 32-bit OpenCL implementation. Provides
  `lib32-opencl-nvidia=620.73.04`, `lib32-opencl-driver`; conflicts with
  `lib32-opencl-nvidia`.
- `nvidia-open-dkms-test` — open kernel-module sources for DKMS, carrying the
  two patches. Provides `nvidia-open-dkms=620.73.04`, `nvidia-open`,
  `nvidia-dkms`, `NVIDIA-MODULE`; conflicts with the regular kernel-module
  packages. Depends on the concrete `nvidia-util-test=620.73.04` so the
  matching patched userspace is always pulled in.

Because every split conflicts with its regular counterpart, the test variant
**displaces** the production stack rather than installing alongside it (both
own the same driver files). Dependents that require `nvidia-utils`,
`opencl-nvidia`, `nvidia-open-dkms`, etc. resolve transparently through the
versioned provides, exactly like `devario-libs/nvidia-580xx-utils`.

## Publishing

Publish all four outputs together into `devario-bleeding-edge` only. This is
a test fix, not a promotion: do **not** publish it into `devario-core` or
remove the regular `nvidia-utils` stack. Users opt in by installing
`nvidia-util-test` (which conflicts with and displaces `nvidia-utils`) and
revert by reinstalling the regular packages. The `1:580xx` legacy-branch
packages in `devario-libs` are unaffected.

## Upstream

`620.73.04` is the driver branch Devario currently ships. Sources:

- <https://download.nvidia.com/XFree86/Linux-x86_64/620.73.04/NVIDIA-Linux-x86_64-620.73.04.run>
- <https://download.nvidia.com/XFree86/NVIDIA-kernel-module-source/NVIDIA-kernel-module-source-620.73.04.tar.xz>

Both archives are pinned by SHA-512 in the PKGBUILD. The `.run` archive is
extracted with `--extract-only`; `nvidia-installer` is never executed.

## Packaging changes from 615

- Adds `libnvidia-wayland-client`, which the 620 userspace uses for
  `nvidia-settings` on Wayland.
- Adds the 620 NGX payload: `libnvidia-ngx-builtin-dlssd.so.310.9.0` and
  `ngx-builtins/nvngx_dlssd.dll`.
- Installs `supported-gpus/supported-gpus.json` under
  `/usr/share/doc/nvidia/`, which Devario's NVIDIA target helper reads for
  hardware selection.
- Keeps `NVreg_UseKernelSuspendNotifiers=1`, `/var/tmp` video-memory
  preservation, nouveau/nova blacklisting, and the existing suspend/hibernate
  service cleanup script.

## Linux 7.3 patch

`fix-runtime-D3-620.patch` is a rebased version of the runtime-D3 sysfs fix
the 615 DKMS recipe used. The 620.73.04 driver still calls `filp_open()`
without entering the initial filesystem context on Linux 7.3, so the patch
adds `scoped_with_init_fs()` for 7.3 and later. The patch applies cleanly to
the 620 source tarball.

All five modules were compiled against Devario `7.3.1-1.2-devario` headers
during beta validation.

## Build

From this directory:

```sh
shelly build --review-only --json PKGBUILD
shelly build --reviewed --nosign PKGBUILD
```

The same build includes the 32-bit libraries and the OpenCL split package.

Shelly review reports a dynamic-command warning for the DKMS module index
arithmetic; it is intentional, indexing the five DKMS module entries.
`nvidia-util-test.install` compares the previously installed driver version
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

- `620.73.04` is a version bump of the promoted 620 recipe (`pkgrel`
  reset to 1). Both source archives match NVIDIA's published SHA-256
  sums, both local patches apply cleanly to the 620.73.04 kernel-module
  tarball, and every file the recipe installs is present in the extracted
  `.run` (64-bit and 32-bit); the NGX DLSSD payload is still `310.9.0`.
  A fresh build and DKMS compile against the Devario kernel headers are
  still required before publication.
- Both 64-bit and 32-bit archives contain the expected versioned libraries,
  firmware, ICD manifests, and NGX payload; SONAME links resolve inside the
  staged package.
- `nvidia-open-dkms-test` carries the patched source tree and a complete
  `dkms.conf` declaring all five modules with `kernel-open` build locations.
- Package versions match each other and the exact `nvidia-util-test=620.73.04`
  dependency used by DKMS; the bundled multilib payload shares its version.

## Explicit-sync semaphore-surface fixes (bleeding-edge)

Two extra kernel-source patches target the NVIDIA Wayland explicit-sync
periodic freeze / slab leak tracked in
[NVIDIA/open-gpu-kernel-modules#1331](https://github.com/NVIDIA/open-gpu-kernel-modules/issues/1331).
Both apply to the `NVIDIA-kernel-module-source-620.73.04` tarball with
`patch -Np1` and are carried by the `nvidia-open-dkms-test` split package. They are
the kernel-side counterpart of the `__NV_DISABLE_EXPLICIT_SYNC=1` /
`WLR_RENDER_NO_EXPLICIT_SYNC=1` workarounds.

- `fix-semsurf-already-signalled-leak.patch` — frees the
  `NvKmsKapiSemaphoreSurfaceCallback` on the `NVOS_STATUS_ERROR_ALREADY_SIGNALLED`
  path of `nvKmsKapiRegisterSemaphoreSurfaceCallback()`
  (`src/nvidia-modeset/kapi/src/nvkms-kapi-sync.c`). RM never stores the waiter
  on that path, so the callback can never run and no handle escapes; freeing it
  is UAF-safe. This is the verified one-line leak fix from issue #1331, still
  absent upstream in 620.73.04.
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

Validation so far: both patches apply cleanly to the 620 kernel source tree
(`patch -Np1 --dry-run`), the PKGBUILD passes `bash -n`, and `.SRCINFO` was
regenerated with Shelly. A full `shelly build` plus DKMS compile against the
Devario kernel headers and a hardware freeze/leak regression are still required
before promotion.
