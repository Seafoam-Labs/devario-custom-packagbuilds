# hunspell for Shelly

Based on [Arch's packaging](https://gitlab.archlinux.org/archlinux/packaging/packages/hunspell/-/blob/main/PKGBUILD),
this recipe builds `1.7.6-1` from the upstream release tarball with source
checksum verification enabled. It explicitly provides `libhunspell-1.7.so=0-64` and
checks the installed library's ELF class and SONAME before packaging.

From this repository's root:

```sh
shelly build --review-only --json ./hunspell/PKGBUILD
shelly build --isolated --check ./hunspell/PKGBUILD
```

Bash syntax, generated metadata, and Shelly review passed for the earlier `1.7.3-2`
build, where a native unprivileged Shelly build produced the package successfully and
all 145 upstream tests passed. The `1.7.6-1` bump keeps the same build, check and
install steps and still needs its own isolated build and review run.
See [the dependency build guide](../../docs/DEPENDENCY-BUILDS.md) for build ordering,
repository publication, and the limits of local isolated-build validation.
