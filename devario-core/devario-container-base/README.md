# devario-container-base

Meta package stating, once, the dependency set shared by the Devario OCI base
image and the `systemd-nspawn` bootstrap root: a shell plus `shelly-cli`,
`devario-filesystem`, `devario-keyring`, the certificate and crypto tools a
build needs, and eight CI conveniences. The measured sizes, the pipeline that
consumes it and the reasoning below live in `devario-os/docs/CONTAINERS.md`.

## What the recipe owns

- `depends`, the only copy of the package set. `devario-filesystem` must stay
  first: `glibc` depends on the bare name `filesystem`, and Shelly prefers a
  literal package over a virtual provider unless an already-selected package
  satisfies the dependency (`Shelly.Rlpm/src/structs/Resolver.zig`), so letting
  anything else reach that dependency first installs the package this set
  conflicts with. Entries stay bare names or minimums; exact pins belong to the
  image build's requested set and recorded inventory.
- `/etc/shelly.conf`, the `devario-base` copy with two container overrides:
  `DisableSandboxNetwork` added, because an unprivileged container cannot
  unshare a network namespace and the RLPM hook worker would abort, and
  `DownloadUser` removed, because nothing here creates that user.
- The Shelly state directories and the gpg-agent socket activation links that
  `devario-base` ships on an installed system. Inside an OCI container they are
  inert — this set has no systemd — and exist for the nspawn bootstrap root,
  which `systemd-nspawn` does boot. The `alpm` sysusers entry is deliberately
  not duplicated: it belongs to the libalpm backend, and RLPM resolves its
  download sandbox user from `DownloadUser`, which this configuration leaves
  unset.
- `/usr/bin/devario-container-entrypoint`, which creates the package-signing
  keyring on first run. A container does not boot systemd, so
  `shelly-keyring-init.service` cannot run, and a baked keyring would
  redistribute a private key to every container from that image.

The recipe does not `provide`/`conflict`/`replace` `base`: `devario-base`
already claims it, and two providers make every later dependency on `base`
ambiguous.

## Placement

Under `devario-core/`, the repository it publishes to. `devario-keyring` sits in
`devario-installer/`, which is not a published repository, so that directory is
not a usable home. `zip`, `time` and `unzip` resolve in `devario-development`
and `devario-utilities`, so a build enabling only `devario-core` cannot install
this package.

## Validation

`python3 tests/test_container_base_recipe.py` from the repository root. Run the
file by itself: `unittest discover` cannot import these dashed test names and
silently reports no tests. It checks the metadata field set, the `depends` list
and its ordering, that `.SRCINFO` agrees with `PKGBUILD` in both directions and — when
Shelly is installed — equals `shelly build --makesrcinfo PKGBUILD` byte for byte, the configuration
diff against `devario-base`, the staged `package()` output, and the entrypoint's
once-only keyring init, failure reporting and `CMD` fallback.

`devario-os/scripts/build-packages-core.py` builds the recipe from
`devario-os/packages/devario-container-base/`, which carries a byte-identical
copy of `PKGBUILD`, `shelly.conf` and the entrypoint. Update both trees
together.
