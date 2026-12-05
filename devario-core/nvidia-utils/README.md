# NVIDIA driver stack for Devario

Current-production NVIDIA stack for x86_64 (`620.85.02`), originally
promoted from the `devario-bleeding-edge` `nvidia-utils` beta
(`620.70.06-2`). This recipe produces four packages at the same versions
expected by Devario's installer and target configuration helper:

- `nvidia-utils` — userspace driver, firmware, utilities, X driver, and
  Vulkan/EGL/OpenCL-adjacent payload, including the 32-bit driver libraries.
- `opencl-nvidia` — OpenCL implementation and ICD manifest.
- `lib32-opencl-nvidia` — 32-bit OpenCL implementation.
- `nvidia-open-dkms` — open kernel-module sources for DKMS.

`nvidia-utils` provides `lib32-nvidia-utils=620.85.02`,
`lib32-vulkan-driver`, `lib32-opengl-driver`, and `lib32-nvidia-libgl`. It
conflicts with and replaces the old standalone `lib32-nvidia-utils` and
`lib32-nvidia-libgl` packages, taking ownership of their driver libraries
under `/usr/lib32`. Its dependencies include `lib32-zlib`,
`lib32-gcc-libs`, and `lib32-libglvnd`. Requests for `lib32-nvidia-utils`
resolve through the versioned provide, so the standalone recipe retired
with this promotion.

## Publishing

Publish all four outputs together into `devario-core` and, in the same
repository refresh:

- remove the superseded `nvidia-utils` (620.73.04-2), `opencl-nvidia`
  (620.73.04-2), `nvidia-open-dkms` (620.73.04-2), and `lib32-opencl-nvidia`
  (620.73.04-2) archives from the `devario-core` database.

Earlier promotions retired the 615 stack (`nvidia-utils` 615.78.08-1,
`opencl-nvidia` 615.71.09-1, `nvidia-open-dkms` 615.78.08-1,
`lib32-nvidia-utils` 615.78.08-1) and the standalone `lib32-nvidia-utils`
recipe in `devario-libs`.

These packages use the normal current-branch names rather than a versioned
`620xx` namespace; the higher version supersedes the 615 stack wherever
`devario-core` is enabled. The `1:580xx` legacy-branch packages in
`devario-libs` are unaffected.

## Upstream

`620.85.02` is the latest stable general-release driver on the XFree86
mirror (published 2026-11-29) and the branch Devario currently ships.
NVIDIA's `latest.txt` still lists `620.73.04` as the recommended
production release, but `620.85.02` is the newer general release.
Sources:

- <https://download.nvidia.com/XFree86/Linux-x86_64/620.85.02/NVIDIA-Linux-x86_64-620.85.02.run>
- <https://download.nvidia.com/XFree86/NVIDIA-kernel-module-source/NVIDIA-kernel-module-source-620.85.02.tar.xz>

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

## Linux 7.3 patch (dropped in 620.85.02)

`fix-runtime-D3-620.patch` wrapped the `filp_open()` in
`nv_get_pci_sysfs_config()` with `scoped_with_init_fs()` for Linux 7.3.
620.85.02 removed that sysfs config-file path entirely (PCI config space is
now read through the kernel's `pci_read_config_*` APIs), and upstream added
`current->fs == NULL` guards to the remaining `filp_open()` call sites, so
the patch no longer has a target and was dropped. The
`fix-supported-sensor-limits.patch` still applies cleanly and is retained.

## Build

From this directory:

```sh
shelly build --review-only --json PKGBUILD
shelly build --reviewed --nosign PKGBUILD
```

The same build includes the 32-bit libraries and the OpenCL split package.

Shelly review reports a dynamic-command warning for the DKMS module index
arithmetic; it is intentional, indexing the five DKMS module entries.
`nvidia-utils.install` compares the previously installed driver version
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

- `620.85.02` is a version bump to the latest stable general release
  (`pkgrel` reset to 1). Both source archives were downloaded and match
  NVIDIA's published SHA-256 sums, the remaining local patch applies
  cleanly to the 620.85.02 kernel-module tarball (`patch -Np1 --dry-run`),
  and every file the recipe installs is present in the extracted
  `.run` (64-bit and 32-bit); the NGX DLSSD payload is still `310.9.0`.
  A fresh build and DKMS compile against the Devario kernel headers are
  still required before publication.
- Both 64-bit and 32-bit archives contain the expected versioned libraries,
  firmware, ICD manifests, and NGX payload; SONAME links resolve inside the
  staged package.
- `nvidia-open-dkms` carries the patched source tree and a complete
  `dkms.conf` declaring all five modules with `kernel-open` build locations.
- Package versions match each other and the exact `nvidia-utils=620.85.02`
  dependency used by DKMS; the bundled multilib payload shares its version.
