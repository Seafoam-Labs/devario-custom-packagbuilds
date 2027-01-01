# zlib for Shelly isolated builds

This recipe builds `zlib`, `zlib-static`, and `minizip` version `1:1.4-1`,
based on [Arch's zlib packaging](https://gitlab.archlinux.org/archlinux/packaging/packages/zlib/-/blob/main/PKGBUILD).
It retains the explicit `libz.so=1-64` provision alongside the bare `libz.so`
provide so dependents can pin the ABI shared with `zlib-ng-compat`.

Upstream zlib 1.4 now installs minizip's `ints.h`, so the former local header
patch is no longer needed. The recipe declares the autotools dependencies,
builds minizip against the newly built zlib, installs the static library
directly so split packaging does not depend on function order, and removes
libtool metadata containing temporary build paths. Release signature
verification remains enabled with the bundled Mark Adler key.

From the repository root, run the security reviews and isolated test builds
with:

```sh
python3 scripts/build_recipe.py --review-only devario-core/zlib devario-libs/lib32-zlib
python3 scripts/build_recipe.py -c -s devario-core/zlib
python3 scripts/build_recipe.py -c -s devario-libs/lib32-zlib
```

Validation for 1.4:

- The release archive's SHA-256, SHA-512, and BLAKE2 checksums and Mark Adler's
  signature were verified.
- Both recipe security reviews completed without findings.
- Isolated 64-bit and 32-bit builds completed with their `check()` functions
  enabled. Upstream static, shared, and 64-bit zlib tests and the minizip test
  passed.
- Artifacts were produced for `zlib`, `zlib-static`, `minizip`, and
  `lib32-zlib` under `/var/tmp/devario-recipe-out/`.
