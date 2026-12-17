# GCC and runtime split packages for Shelly

This is a custom version of
[Arch's GCC recipe](https://gitlab.archlinux.org/archlinux/packaging/packages/gcc/-/blob/main/PKGBUILD),
pinned to `16.2.1+r23+gd564253eb6c8-3`. Keep `c89`, `c99`, and both patch files
beside the PKGBUILD.

One build produces the complete 30-package compiler/runtime set. Every runtime
output publishes the versioned SONAME provisions Arch publishes for the same
split:

| Package | Explicit provisions |
| --- | --- |
| `libasan` | `libasan.so=8-64` |
| `libatomic` | `libatomic.so=1-64` |
| `libgcc` | `libgcc_s.so=1-64` |
| `libgccjit` | `libgccjit.so=0-64` |
| `libgcobol` | `libgcobol.so=2-64` |
| `libgfortran` | `libgfortran.so=5-64` |
| `libgm2` | `libm2{cor,iso,log,min,pim}.so=21-64` and `=21-32` |
| `libgo` | `libgo.so=25-64` |
| `libgomp` | `libgomp.so=1-64` |
| `libgphobos` | `libgdruntime.so=7-64`, `libgphobos.so=7-64` |
| `libhwasan` | `libhwasan.so=0-64` |
| `libitm` | `libitm.so=1-64` |
| `liblsan` | `liblsan.so=0-64` |
| `libobjc` | `libobjc.so=4-64` |
| `libquadmath` | `libquadmath.so=0-64` |
| `libstdc++` | `libstdc++.so=6-64` |
| `libtsan` | `libtsan.so=2-64` |
| `libubsan` | `libubsan.so=1-64` |
| `lib32-gcc-libs` | `libasan.so=8-32`, `libatomic.so=1-32`, `libgdruntime.so=7-32`, `libgfortran.so=5-32`, `libgo.so=25-32`, `libgomp.so=1-32`, `libgphobos.so=7-32`, `libitm.so=1-32`, `libobjc.so=4-32`, `libquadmath.so=0-32`, `libubsan.so=1-32` |

Each packaging function that publishes a pinned provision checks the library's
ELF class (`ELF64`, or `ELF32` for the multilib pins) and SONAME with `readelf`
before packaging. The checks are derived from the `provides` pins themselves,
so every pin is verified and the two cannot drift apart. Libraries are compiled from the pinned GCC source, not copied
from the worker's installed libraries. The compiler packages retain
exact-version dependencies on their matching runtime packages; publish the
complete set together, including the `gcc-libs` metapackage.

The multilib build installs the 32-bit `omp.h` last, so `package_gcc()` re-runs
libgomp's `install-nodist_libsubincludeHEADERS` target for the 64-bit build
directory. Without it the x86_64 header declares a 12-byte `omp_nest_lock_t`
while the 64-bit `libgomp.so.1` writes 16 bytes, corrupting the memory after
the lock ([Arch work item 48](https://gitlab.archlinux.org/archlinux/packaging/packages/gcc/-/work_items/48)).

The full Arch bootstrap and language support are preserved. The isolated root
needs the declared bootstrap dependencies, including existing `gcc-ada`, `gcc-d`,
Rust, `lib32-glibc`, and `lib32-gcc-libs`; enable a repository that supplies them.
Allow substantial scratch space and build time. Arch's check step collects the
test summary without aborting on every GCC testsuite failure, so inspect that
summary before publication.

```sh
shelly build --review-only --json ./gcc/PKGBUILD
shelly build --isolated --check ./gcc/PKGBUILD
```

Shell syntax, split-package metadata, and local source checksums were checked.
Shelly review warnings refer to upstream command substitutions in `pkgver()` and
the compiler wrappers, and Makefile variable syntax inside the Ada patch. A full
GCC bootstrap has not been executed locally.

See [the dependency build guide](../../docs/DEPENDENCY-BUILDS.md) for repository setup.
See [the multilib build guide](../../docs/MULTILIB-BUILDS.md) for the new glibc,
Linux API headers, and binutils recipes and the toolchain rebuild order.
