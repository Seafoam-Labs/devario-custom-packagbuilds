# lib32-glib2 for Shelly

Based on [Arch's lib32-glib2 recipe](https://gitlab.archlinux.org/archlinux/packaging/packages/lib32-glib2/-/blob/main/PKGBUILD),
built at `2.91.1-1` to match the published `glib2` `2.91.1-1`. Deviations from Arch: there is
no `check()` function, so `checkdepends` and Arch's `lib32-dbus` makedepend are dropped; the
two hooks install under `/usr/share/rlpm/hooks`; and Arch's `0003` timer-test patch is gone,
because 2.91.0 marks that test `can_fail` on x86 itself
([glib!820](https://gitlab.gnome.org/GNOME/glib/-/work_items/820)). `0002` is byte-identical to
the copy in [devario-core/glib2](../../devario-core/glib2/) so one patch text covers both tags.

## Why the isolated build stopped

The worker's job ended before `prepare()` with `IncompleteDependencyPlan` (job transcript
`lib32-glib2.log`). One edge caused it; the rest was cascade:

```text
glib2: libmount.so=1-64 (unsatisfied_dependency)
libsecret: glib2 · pinentry: glib2, libglib-2.0.so=0-64, libsecret, libsecret-1.so=0-64
gnupg: pinentry · shared-mime-info: glib2
```

`glib2` links libmount, and Shelly versions a declared bare `.so` **depend** against the staged
library, so the published `glib2` archive carries `libmount.so=1-64`. But
`util-linux-libs` 2.42.4-3 published only the bare provision, and Shelly keeps a declared bare
**provision** as written. Nothing answered the pin, so glib2 could not enter a build root and
every recipe reaching it — here `shared-mime-info`, `libsecret`, `pinentry` and `gnupg` through
the `git` makedepend — reported the same missing provider.

## Closing it

Publish the provider; never loosen the consumer's pin. `tests/test_abi_soname_pins.py` guards
these provisions.

| Stage | Recipe | Release | Provision the plan needs |
| --- | --- | --- | --- |
| 1 | [devario-core/util-linux](../../devario-core/util-linux/PKGBUILD) | `util-linux-libs 2.42.4-4` | `libmount.so=1-64` |
| 2 | [devario-libs/lib32-util-linux](../lib32-util-linux/PKGBUILD) | `lib32-util-linux 2.42.4-2` | `libmount.so=1-32` |
| 3 | this recipe | `lib32-glib2 2.91.1-1` | — |

Both new provisions match the strings Arch publishes for the same libraries. Stage 2 is needed
because this recipe's own `depends+=(libffi.so libmount.so)` entries are versioned the same way
when its archive is packed: `libffi.so=8-32` already publishes through `lib32-libffi` 3.8.2-1,
`libmount.so=1-32` only exists after stage 2. Without it the rebuilt archive is uninstallable and
every later lib32 plan that installs it stops. `udisks2` and `libblockdev` now name
`libmount.so=1-64` as well, so rebuild them after stage 1, and refresh the worker's repository
database between stages — editing these files changes nothing published.

Copy each complete recipe directory, including `keys/pgp`, to the worker:

```sh
gpg --import ./devario-libs/lib32-glib2/keys/pgp/*.asc
shelly build --review-only --json ./devario-libs/lib32-glib2/PKGBUILD
shelly build --resolve-dependencies --isolated --no-check --json ./devario-libs/lib32-glib2/PKGBUILD
shelly build --isolated --no-check ./devario-libs/lib32-glib2/PKGBUILD
```

## Validation

- `shelly build --resolve-dependencies --isolated --no-check` for this recipe against copies of
  the fourteen published databases reproduces the worker's report exactly: 14 unresolved entries,
  same root, exit 1. The same run with the three Arch repositories appended also fails, so Arch's
  copies do not cover the gap. With stage 1's provisions injected into those database copies the
  plan is complete: 203 packages, no unresolved entries.
- Replacing the published `lib32-glib2` record with what this recipe now publishes, a probe plan
  for `libmount.so=1-32` stays unsatisfied until stage 2's provision is present; with both stages
  a lib32 consumer (`lib32-json-glib`) resolves to 180 packages.
- `git verify-tag` succeeds against a keyring built only from the shipped `keys/pgp`
  exports: signature made by subkey `0E48FD29BACF7A8145D2C51A58647FAF55AC01EF` of primary
  `923B7025EE03C1C59F42684CF0942E894B2EAFA0`, which that file was refreshed to on 2026-12-02.
- Both remaining patches must be re-checked against tag `2.91.1` (commit
  `d4fbf728ceb9d938724377aa4ddd0fefb949ec83`), whose `subprojects/gvdb` gitlink must be present in
  the GVDB clone so `prepare()` needs no extra fetch. `shelly build --updpkgsums` writes the
  current digest for the glib source, the same digest the `glib2` recipe records for that tag.
- Shelly review reports no findings, and `--makesrcinfo` regenerates each touched `.SRCINFO`
  unchanged. The stale `checkdepends` and `lib32-dbus` rows this folder's `.SRCINFO` still carried
  from before the `check()` removal are gone with it.
- All three guards in `tests/test_abi_soname_pins.py` pass, including the new `util-linux` and
  `file` rows and their probes.

Not run: the compile itself, the meson suite, isolated provisioning, and publication. The six
`_verify_soname` probes in `package_lib32-glib2()` fail packaging rather than publish a provision
whose SONAME no longer matches, so a future release that renames one of these libraries stops here.
