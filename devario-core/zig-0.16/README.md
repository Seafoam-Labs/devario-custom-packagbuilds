# Zig 0.16 for Shelly

The prerequisite recipes and build order are documented in
[the Zig build guide](../../docs/ZIG-BUILDS.md).

This recipe builds `zig-0.16 0.16.0-1` for x86_64 from the
[official release source](https://ziglang.org/download/0.16.0/release-notes.html),
using [Arch's Zig packaging](https://gitlab.archlinux.org/archlinux/packaging/packages/zig/-/blob/main/PKGBUILD).
It installs `/usr/bin/zig`, the standard library and toolchain resources under
`/usr/lib/zig`, and the MIT license. Copy this entire directory to the worker;
`skip-futex2-test.patch` must stay beside the PKGBUILD.

The build needs `cmake`, `llvm21`, `llvm21-libs`, `clang21`, and `lld21`, in
addition to the usual base build tools. Checks also require `lib32-glibc`.
The versioned LLVM 21 packages are required even when newer LLVM packages are
installed. The resulting compiler dynamically links to the LLVM 21 toolchain,
so `clang21`, `lld21`, and `llvm21-libs` remain runtime dependencies.
Dependencies use the versions published in `devario-core`: LLVM and its
runtime at `21.1.8-1.1`, and Clang and LLD at `21.1.8-1`. Rebuild Clang and
LLD against that LLVM pair, then publish their rebuilt archives before Zig.
CMake searches `/usr/lib/llvm21` first. Packaging always runs `zig version`
with eager symbol binding, including when `--no-check` skips the full tests.

The recipe retains Arch's upstream relocation fix and the patch that skips
three futex2 tests blocked by build-chroot syscall filters. Every source has a
pinned SHA-256 checksum. Zig's cache stays inside the build directory.

From this repository's root:

```sh
shelly build --review-only --json ./devario-core/zig-0.16/PKGBUILD
shelly build --isolated --check ./devario-core/zig-0.16/PKGBUILD
```

Alternatively, with the declared dependencies installed:

```sh
cd devario-core/zig-0.16
shelly build --check ./PKGBUILD
```

This package provides `zig=0.16.0` and keeps `/usr/bin/zig` and `/usr/lib/zig`,
so existing version-pinned consumers continue to work. It conflicts with the
unversioned `zig` package, which now builds Zig 0.17; install one compiler at a
time. There is no automatic replacement of all `zig` versions. The final Zig compiler targets baseline x86_64, Linux 6.6+, and glibc 2.40+,
matching Arch's recipe. C/C++ compilation flags still come from the worker.

See [the dependency build guide](../../docs/DEPENDENCY-BUILDS.md) for worker repository
setup. Enable repositories providing the versioned LLVM packages and
`lib32-glibc` before building.

The original recipe was validated through CMake configuration with LLVM 21.1.8.
The package rename does not change the compiler build or installed layout.
A full compiler build and upstream test run have not been performed locally.
