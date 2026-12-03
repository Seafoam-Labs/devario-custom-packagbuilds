# Paseo

This recipe builds Paseo from its checksummed upstream source archive and packages
the desktop app, daemon, and CLI. Installed paths are `/opt/Paseo`,
`/usr/bin/paseo-desktop`, and `/usr/bin/paseo`. Shelly manages updates, so
`package()` drops the bundled electron-updater metadata.

Build with Shelly:

```sh
shelly build --isolated --check ./devario-development/paseo/PKGBUILD
```

The build needs network access for the upstream lockfile's JavaScript dependencies
and pinned Electron runtime. Paseo itself is compiled from source; Electron and
upstream native dependency prebuilds remain bundled, which is why the recipe keeps
`!strip` and `!debug`. Caches stay inside `srcdir`. Dependency setup skips mobile
downloads and Git hooks, runs the selected desktop native setup scripts, and applies
upstream's own `patch-package` dependency patches.

Updating the recipe means changing `pkgver`, re-pinning the source checksum with
`shelly build --updpkgsums PKGBUILD`, and rebuilding. The tarball URL follows
`pkgver`, so nothing else is version-coupled.

## Zig editing is not patched in

Earlier revisions of this recipe carried two patches that added `.zig`/`.zon` syntax
highlighting and a ZLS-backed source editor. They were dropped against 0.18.2, which
split `packages/client/src/daemon-client.ts` into a core module plus a facade and
broke the client-side hunks outright. The patches edited Paseo's internal modules, and
upstream refactors those constantly across releases issued every few days; the hunks
that did apply landed hundreds of lines from their recorded offsets, with fuzz. That is
a silent-misplacement risk, not a clean apply.

So `.zig` and `.zon` files open as plain text in the built-in source editor, with no
syntax highlighting and no language server. Point Paseo agents at `zig` and `zls` on
the host PATH and they edit through their own tools; for IDE-style Zig work, use an
editor that ships LSP support.

If native Zig editing is wanted again, the sustainable route is a Paseo plugin, not
source patches. The `@getpaseo/plugin` SDK covers everything the patches needed:
`addFilePanel` claims `zig`/`zon` with a CodeMirror-backed editor, `defineRpc` and
`defineSubscription` carry daemon-side requests and pushed diagnostics, and the plugin
server subprocess has Node APIs and its own dependencies for running ZLS. Plugins
declare `requirements.paseo` instead of assuming internal file layouts, install per
host with `paseo plugin add …`, and survive Paseo updates without a rebuild.

## Tests

`check()` runs the highlight package's own unit tests and validates the desktop
entry. The patch-era suites (ZLS protocol, document synchronization, real-ZLS, and
daemon round-trip) went with the patches.
