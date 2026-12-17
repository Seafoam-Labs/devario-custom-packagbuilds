# curl for Shelly

Based on [Arch's packaging](https://gitlab.archlinux.org/archlinux/packaging/packages/curl/-/blob/main/PKGBUILD),
this recipe builds `curl 8.24.0-1` with explicit `libcurl.so=4-64` and
bare `libcurl.so` provisions. The packaging function checks the installed
library's ELF64 class and SONAME before accepting the declared ABI.

Libtool metadata is removed as with makepkg's default `!libtool` cleanup,
which Shelly's native builder does not perform. Without it, `curl`,
`libcurl-compat` and `libcurl-gnutls` all ship `usr/lib/libcurl.la`, and
isolated roots containing more than one of them abort provisioning with
`FileConflicts` (hit by `spotify-launcher`, which depends on
`libcurl-gnutls` alongside the bootstrap `curl`).

Source checksums and upstream build settings are retained, as is signature
verification where present in Arch's recipe. The upstream split build also produces `libcurl-compat` and `libcurl-gnutls`. The requested provision belongs to the `curl` package.

Copy the whole directory to the worker. For signed sources, the invoking builder
account must have the release keys listed in `validpgpkeys` in its GPG keyring.

From the repository root:

```sh
shelly build --review-only --json ./curl/PKGBUILD
shelly build --isolated --check ./curl/PKGBUILD
```

Bash syntax, generated `.SRCINFO`, and any bundled source checksums passed
validation. The ABI helper accepted the installed host library and rejected a
wrong SONAME. Shelly review completed with warnings about dynamic shell expressions or Makefile variables in the retained upstream inputs; see [the ABI build guide](../../docs/ABI-BUILDS.md).
A full package build and upstream test run have not been performed.

See [the ABI build guide](../../docs/ABI-BUILDS.md) for build order and publication.
