# kmod for Shelly

Based on [Arch's kmod recipe](https://gitlab.archlinux.org/archlinux/packaging/packages/kmod/-/commit/2044fc087be9dc9ab06e10a4573507006ac9cf21),
this builds `kmod 34.4-1` from the signed upstream Git tag. Arch's Meson options,
tests, and `strip` option are retained; the depmod hook and script install under
`/usr/share/rlpm` instead of pacman's directories.

The package provides the bare `libkmod.so` and the `libkmod.so=2-64` SONAME pin
that libblockdev and, through it, udisks2 require. `package()` probes the
installed library's ELF64 class and SONAME, so a stale provision fails the build
instead of publishing.

## Signed source

`validpgpkeys` pins the only upstream signer, whose public key ships at
`keys/pgp/`:

```text
EAB33C9690013C733916AC839BA2A5A630CBEA53  Lucas De Marchi
```

Tags `v34.3` and `v34.4` both carry signatures from that key, so no key rotation
is involved.

The 2026-12-03 worker build of 34.4 stopped at `Verifying Git signature: kmod`
with `MissingPgpKey` because the uploaded PKGBUILD had no `validpgpkeys` entry:
Shelly prepares and exports only the keys named there, so the isolated guest's
keyring held no key for the signer and GnuPG could not check the tag. Restoring
the pin is the whole repair — the worker's checksum for the tag was already
correct, and `shelly build --updpkgsums` reproduces it unchanged.

Copy the whole directory to the worker, including `keys/pgp`, and import the key
as the account that invokes Shelly. `validpgpkeys` identifies allowed keys; it
does not import them:

```sh
gpg --import ./devario-core/kmod/keys/pgp/*.asc
shelly build --review-only --json ./devario-core/kmod/PKGBUILD
shelly build --isolated --check ./devario-core/kmod/PKGBUILD
```

## Validation

- In a fresh keyring holding only the bundled export, `git tag -v v34.4` reports
  a good signature from the pinned fingerprint, mirroring the keyring Shelly
  gives the isolated guest.
- `shelly build --updpkgsums` recomputed the Git source checksum as
  `cf2657be284d0d116b5f2a679b1391e3bbbeaf3c815d1e92291585cecccdaada` and updated
  `.SRCINFO`; regenerating the metadata reproduces the committed `.SRCINFO`.
  Review passes with its one standing warning about the runtime-computed
  `depmod` argument in `depmod.script`.
- 34.4 keeps libtool version `2.5.1`, so the library remains `libkmod.so.2` and
  the ABI pin is unchanged; the published `kmod 34.3-2` on the host confirms the
  SONAME, and `tests/test_abi_soname_pins.py` still lists the matching pair.
- The isolated build has not been rerun here: Shelly's privileged coordinator
  needs an interactive sudo password. Run the isolated command above on the
  worker before publishing.

See [the dependency build guide](../../docs/DEPENDENCY-BUILDS.md) for build ordering
and publishing the updated ABI provision.
