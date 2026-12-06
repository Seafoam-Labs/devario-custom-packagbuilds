libc++ 23.1.7-1 for Devario Core

Source packaging:
https://gitlab.archlinux.org/archlinux/packaging/packages/libcplusplus
Commit: 5f80c9575eace96afcc7c394374fd049e2011c7d

This recipe supplies the libc++ and libc++abi split pair for the LLVM 23.1.7
toolchain. libc++ depends on libc++abi at the exact package version, so both
outputs are built and published together and move with the llvm family.

The stand-alone runtimes build keeps Arch's layout: headers in
/usr/include/c++/v1 and libraries in /usr/lib, without a per-target runtime
directory. It needs only clang, CMake and Ninja; libc++'s tests and benchmarks
are disabled, so the LLVM CMake package and lit are not build inputs. libc++
also declares libatomic, which its clang-built shared library records in
DT_NEEDED where Arch's makepkg --as-needed link drops it.

Local changes from Arch: pkgver follows the llvm family instead of Arch's
23.1.1-1 packaging release, cmake is pinned to >=3.20.0 as in the sibling
recipes, CMAKE_BUILD_PARALLEL_LEVEL defaults to nproc while honouring a worker
override, test and benchmark targets are off (the upstream check() only stubs
out the slow suite), and the chrono patch is the llvm pkgbase copy (the
stand-alone repository's copy differs only by an "Upstream MR: TODO" line).
Checksums stay sha512 as in Arch's recipe.

Copy the complete directory, including the libc++ chrono patch and keys/pgp
public keys, to the worker. Import the listed public keys as the build account
after checking their fingerprints against validpgpkeys.

Validation: Bash syntax, source and patch sha512 checksums, the 23.1.7 source
signature against the shipped keys, Shelly review, and matching
makepkg/Shelly metadata (.SRCINFO regenerates unchanged).
