# ffcall for Shelly isolated builds

This recipe builds `ffcall 2.6-1`, based on
[Arch's ffcall recipe](https://gitlab.archlinux.org/archlinux/packaging/packages/ffcall/-/blob/main/PKGBUILD).

The isolated build stopped at `Verifying source signature: libffcall-2.6.tar.gz`
with `MissingPgpKey`. Upstream rotated its release signing key: the 2.6 archive
carries one EdDSA signature from
`E0FFBD975397F77A32AB76ECB6301D9E1BBEAC08` (Bruno Haible (Free Software
Development) <bruno@clisp.org>, created 2025-01-28, expires 2030-01-27), while
Arch pinned and shipped the RSA key
`9001B85AF9E1B83DF1BDA942F5BE8B267C6A406D` (Bruno Haible (Open Source
Development)), which signed 2.5 and older and expired 2025-02-10. Shelly exports
only the keys named in `validpgpkeys` into the isolated root, so the guest
keyring held no key for the actual signer and GnuPG could not check the
signature. This recipe pins the new fingerprint and bundles its public key,
which is the same key already used by
[libsigsegv](../libsigsegv/PKGBUILD); the superseded key is dropped.

The bundled export comes from keyserver.ubuntu.com and retains the 2025-01-28
direct-key certification the retired RSA key made on the new one. With both keys
imported, `gpg --check-sigs` reports that certification good, so the rotation is
traceable back to the key this recipe previously pinned.

Upload the whole directory to Remora, including `keys/pgp`. Import the bundled
key as the account that runs the builder, after checking its fingerprint against
`validpgpkeys`; `validpgpkeys` only identifies allowed keys, it does not import
them:

```sh
cd ffcall
gpg --import ./keys/pgp/E0FFBD975397F77A32AB76ECB6301D9E1BBEAC08.asc
shelly build --review-only --json ./PKGBUILD
shelly build --isolated --check ./PKGBUILD
```

Release 2.6 only adds arm64 Windows support and fixes arm64 macOS callbacks, so
nothing else changes: the source directory is still `libffcall-2.6`, and Arch's
`--with-pic --disable-static`, the fat-LTO `CFLAGS`, the `!makeflags` option, the
`htmldir` override, and `make check` are retained. Signature verification and the
source checksum stay enabled.

Validation:

- `shelly build --updpkgsums` recomputes the pinned SHA-256
  `7e3951d642a1884adaf7f15c60df1bf8fbde686daa9fa69df1a514471b8cff39` unchanged,
  and Bash syntax plus `.SRCINFO` regeneration and review passed (no findings).
- `gpg --verify` of the release signature against the retrieved tarball, in a
  fresh keyring holding only the bundled key, reports a good signature from the
  listed fingerprint. That mirrors the keyring Shelly gives the isolated guest.
- Shelly's native unprivileged builder verified the source, ran `check()`, and
  produced `ffcall-2.6-1-x86_64.pkg.tar.zst`. The avcall and vacall minitests
  left no unmatched cases in C or C++, and the trampoline and callback
  `trampoline_r` `test1`/`test2` programs reported `Works, test1 passed.` and
  `test2 passed.`.
- The packaged SONAMEs are unchanged from 2.5 — `libffcall.so.0`,
  `libavcall.so.1`, `libcallback.so.1`, and `libtrampoline.so.1` — because 2.6
  bumps only the libtool revision of each. Dependent packages need no rebuild.

The isolated nspawn build could not be run here: Shelly's privileged coordinator
needs an interactive sudo password in this environment. Run the isolated command
above on the Remora worker before publishing. No host packages were installed
for testing.
