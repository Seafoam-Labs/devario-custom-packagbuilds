# Venus Vulkan guest driver

This recipe builds only the VirtIO Vulkan driver from Mesa 26.3.3 for x86_64
Devario guests. It installs `libvulkan_virtio.so`, `virtio_icd.json`, and the
upstream license. Wayland and X11 presentation are enabled. Existing Mesa
packages continue to supply OpenGL, physical GPU drivers, and Vulkan layers.

The recipe carries `0001-venus-preserve-identity-use-wsi-blit-policy.patch`,
adapted for 26.3.3 while preserving the identity/blit policy from the 26.2.4
series. Venus keeps its public DRM/PCI identity for
all applications; its WSI device explicitly requests the PRIME buffer-blit path
for NVIDIA instead of falsifying device properties. The older NVIDIA-driver
software-WSI restriction remains in place. No application or engine name selects
the workaround.

The recipe builds only Venus, including its private copy of Mesa's common WSI.
This does not patch the WSI embedded in other installed Vulkan drivers.
`check()` compiles and runs the production Venus initialization and WSI selection
functions with test doubles to check identity preservation, the NVIDIA copy
policy, the older-driver restriction, unaffected native paths, the virtio-mmio
presentation override, and initialization failure. It does not require a GPU.

This patch addresses device identification and WSI path selection. The recorded
Zink modifier, memory-allocation, and synchronization errors remain separate
acceptance work. A successful build or policy test does not qualify the package
for automatic VM rollout.

The version and epoch match the inspected Devario repository snapshot. The
implicit Vulkan layers dependency is pinned to the same upstream Mesa version;
update these packages together when moving to another Mesa release. This recipe
does not require rebuilding unrelated Mesa drivers for the current snapshot.
The devario-core mesa recipe excludes the virtio driver, so this recipe is the
sole producer of `vulkan-virtio`; publishing mesa must not reintroduce the split.

The source checksum and release signing fingerprint were checked against upstream
release metadata and the Mesa keys shipped with `devario-core/mesa`; the
[official Arch Mesa recipe](https://gitlab.archlinux.org/archlinux/packaging/packages/mesa/-/blob/main/PKGBUILD)
is the packaging reference. The source archive is downloaded from the Mesa
release server and verified with
SHA-256 and its detached signature. Make the upstream release key available to
the build account, verifying the signer's fingerprint before importing it;
`71C4B75620BC75708B4BDB254C95FAAB3EB073EC` (Dylan Baker) signs 26.3.3, and
`57551DE15B968F6341C248F68D8E31AFC32428A6` (Eric Engestrom) signed earlier
releases.

From the package repository root:

```sh
shelly build --review-only --json ./devario-core/vulkan-virtio/PKGBUILD
shelly build --isolated ./devario-core/vulkan-virtio/PKGBUILD
```

Build and publish the signed package through the normal Devario repository
workflow before adding it to a release ISO. The guest driver also requires a
Venus-capable host configuration; packaging alone does not enable accelerated
Vulkan. See the OS repository's `docs/VENUS-VIRTIO-PLAN.md` for host setup and
live/installed image acceptance.

Validation on 2026-10-05: source SHA-256 matched upstream metadata and the
detached signature verified successfully. The recipe's build and package
functions completed in a temporary directory on the development host. The
three-file payload, ICD library reference, dynamic library dependencies, and
exported Vulkan ICD entry point were checked. Bash syntax and Shelly metadata
generation passed; Shelly review reported no findings. A clean isolated package
build, signed publication, ISO integration, and VM graphics acceptance remain
pending.

Validation of release 2 on 2026-10-06: the patch applied without fuzz to the
checksum-verified Mesa 26.2.4 archive. The recipe's `prepare()`, `build()`, and
`package()` functions completed on the development host with no compiler
warnings. Generated metadata, patch checksum, upgrade ordering, ICD reference,
and the three-file payload passed checks; Shelly review reported no findings.
Six real-driver probes in an NVIDIA RTX 5090 / proprietary 615.71.09 Venus VM
confirmed the original wlroots failure, restored guest DRM identity with the
patched renderer, retained the workaround for unnamed clients, other engines,
and wlroots instances enabling `VK_KHR_surface`, and preserved the Gamescope
exception. These probes test device identity, not full desktop acceptance.
An isolated signed package build and full NVIDIA desktop, greeter, client, and
installer acceptance are still required before publication.

Validation of release 3 on 2026-10-07: the replacement patch applied without fuzz
or offsets to the checksum-verified Mesa 26.2.4 archive. The recipe's `prepare()`,
`build()`, `check()`, and `package()` functions completed in a temporary directory
on the development host; compilation reported no warnings. The policy tests,
source/patch/test checksums, regenerated `.SRCINFO`, package upgrade ordering,
ICD library reference, exported ICD entry point, and exact three-file payload
passed. Shelly review reported no findings. This run did not repeat signature
verification of the unchanged source archive or the release 2 VM identity probes.
An isolated signed package build and full VM/client acceptance remain pending.

Validation of the 26.3.2 update on 2026-12-13: the Mesa 26.3.2 archive signature
verified against Dylan Baker's key shipped with the devario-core/mesa recipe,
and its SHA-256/B2-256 checksums were recomputed from the downloaded archive.
The identity/blit-policy patch applied cleanly to the 26.3.2 tree without fuzz
or offsets; its checksum is unchanged. The policy `check()` test passed against
the patched 26.3.2 tree (Venus identity, old-driver policy, WSI forced blit,
native paths, and init failure). `.SRCINFO` was regenerated and Shelly metadata
parsing passed. The Venus-only build and policy check passed in an isolated
container build; an isolated signed package build remains pending.

Validation of the 26.3.3 update on 2026-12-22: the archive signature verified
against Dylan Baker's shipped key and the SHA-256/B2-256 checksums were
recomputed with Shelly. The refreshed patch applied cleanly without fuzz or
offsets; the policy `check()` passed, and the Venus-only isolated build and
package completed successfully. Shelly review reported no findings. Signed
publication and VM/desktop acceptance remain separate release gates.
