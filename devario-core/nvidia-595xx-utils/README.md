# NVIDIA 595xx for Devario

Packages the latest general-release driver of NVIDIA's 595 branch
(**595.112.13**, published 2026-11-14) as a versioned side stack in
`devario-core`. It is adapted from the current-branch
`../nvidia-utils` recipe (620.85.02), which is itself adapted from Arch
Linux packaging; the versioned naming and conflict/provide layout follow
the `devario-libs/nvidia-580xx-utils` stack. The `.run` archive is
extracted with `--extract-only`; `nvidia-installer` is never executed.

This recipe produces five packages:

- `nvidia-595xx-utils` — userspace driver, GSP firmware, utilities, X
  driver, Vulkan/EGL payload, and the bundled 32-bit driver libraries
  (provides `lib32-nvidia-utils=595.112.13`), as the current-branch
  `nvidia-utils` does.
- `opencl-nvidia-595xx` — OpenCL implementation and ICD manifest.
- `lib32-opencl-nvidia-595xx` — 32-bit OpenCL implementation.
- `nvidia-595xx-dkms` — proprietary kernel-module sources for DKMS.
- `nvidia-595xx-open-dkms` — open kernel-module sources for DKMS
  (MIT AND GPL-2.0-only), from the separate upstream kernel-module
  tarball with `fix-supported-sensor-limits.patch` applied.

## Relationship to the other NVIDIA stacks

595 is a new-feature branch between the 580 legacy production branch and
the current 620 branch. It supports **Turing and newer GPUs**; Maxwell,
Pascal and Volta are marked `legacybranch: 580.xx` in its
`supported-gpus.json` and remain on the `1:580xx` stack in `devario-libs`.

The packages use versioned `595xx` names and provide
`nvidia-utils=595.112.13`, `nvidia-dkms=595.112.13`,
`nvidia-open-dkms=595.112.13`, `opencl-nvidia=595.112.13` and the lib32
equivalents. Conflicts with the unversioned names make this stack mutually
exclusive with both the current-branch `nvidia-utils` (620) and the
`580xx` stack, which provide the same virtual names. Install exactly one
NVIDIA userspace stack; the two DKMS variants also conflict with each
other through `NVIDIA-MODULE`. No epoch is needed: these are new package
names with no prior Devario releases.

## Differences from the 620 current-branch recipe

- 595 ships no `libnvidia-fmdrv`, `libnvidia-imex`, built-in NGX DLSSD
  payload (`libnvidia-ngx-builtin-dlssd`, `ngx-builtins/`) or
  `dlsnetparams.csv`; those installs are dropped. Everything else the 620
  recipe installs, including `libnvidia-wayland-client`,
  `libnvidia-tileiras`, VulkanSC and `supported-gpus.json`, is present in
  the 595.112.13 `.run` (64-bit and 32-bit) and retained.
- Both the proprietary `kernel/` and the open `kernel-open/` module trees
  register `NVreg_UseKernelSuspendNotifiers`, and
  `NVreg_PreserveVideoMemoryAllocations` defaults to auto (2), so the
  modprobe drop-in enables the notifiers with `/var/tmp` storage and needs
  no explicit preservation option. The legacy nvidia-suspend/hibernate
  services are shipped but not enabled; `nvidia-595xx-utils.install`
  disables them on upgrades from pre-595.58.03 versions and on removal.
- The CachyOS 580xx patch set (atomic modesetting, IBT, KDE hardware
  cursor) and desktop workarounds are not imported; they target the 580
  sources. DRM KMS and fbdev stay explicitly enabled via the modprobe
  drop-in instead.
- `fix-supported-sensor-limits.patch` applies cleanly to the 595.112.13
  open-module tarball (`patch -Np1 --dry-run`, offset −1) and is retained.
  The 595 `utils.mk` only carries a `DATE` identity line, so the HOSTNAME
  and WHOAMI overrides used by the 580xx recipe are unnecessary.

## Build

From this directory:

```sh
shelly build --review-only --json PKGBUILD
shelly build --reviewed --nosign PKGBUILD
```

Or use the isolated container build from the repository root:

```sh
scripts/build_recipe.py devario-core/nvidia-595xx-utils
```

The build needs the worker's `devario-core` and `devario-libs` repositories
so the dependency closure can resolve `libglvnd`, `egl-wayland`,
`egl-wayland2`, `egl-gbm`, `egl-x11` and the `lib32-*` packages. Shelly
review reports a dynamic-command warning for the DKMS module index
arithmetic; it is intentional, indexing the five DKMS module entries in
both module trees.

Regenerate metadata after recipe changes:

```sh
printf 'y\n' | shelly build --makesrcinfo PKGBUILD > .SRCINFO
```

## Verification

- Both source archives were downloaded from the XFree86 mirror and pinned
  by SHA-512 in the PKGBUILD (`.run` SHA-256
  `786bdedcb2fee53dcac627cdbdee9a25fcac50c7ac7c660b2398334c25cc833f`,
  open tarball SHA-256
  `28c2621845560d29b17d49a4affdca1c64aa72bb83ee040a198ce6b0b70afce7`).
- Every file the recipe installs was checked present in the extracted
  595.112.13 `.run`, 64-bit and 32-bit, including firmware, ICD manifests,
  application profiles, man pages, systemd units and the persistenced
  init template.
- Both DKMS trees contain all five modules (nvidia, nvidia-uvm,
  nvidia-modeset, nvidia-drm, nvidia-peermem) and the `__VERSION_STRING` /
  `__JOBS` / `__DKMS_MODULES` templates the prepare step fills.
- A fresh build and DKMS compile against the Devario kernel headers are
  still required before publication, as are GPU rendering and
  suspend/resume checks on target hardware.