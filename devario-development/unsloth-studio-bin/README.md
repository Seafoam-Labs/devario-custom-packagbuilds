# unsloth-studio-bin

[Unsloth Studio](https://unsloth.ai) is the local app for running and training
open models (LLMs and diffusion models). Upstream ships it as **Unsloth
Desktop**, a Tauri 2 / WebKitGTK shell, through
[GitHub releases](https://github.com/unslothai/unsloth/releases) of the
`unslothai/unsloth` repository. This recipe repackages the official Ubuntu
`.deb` for Devario.

## Source and provenance

Release [v0.1.929-beta](https://github.com/unslothai/unsloth/releases/tag/v0.1.929-beta)
("Qwen4 is here!", published 2026-12-04), asset `Unsloth-Desktop-Ubuntu.deb`
(24,386,210 bytes), retrieved 2026-12-04:

- SHA-256 `859c9f14e679b9172dd4f598ab1a5e7afbd444661472fd8ac7b36a2f64726233`,
  taken from the GitHub release asset digest and verified by local download.
- Upstream also publishes an ARM64 `.deb` and a 178 MB AppImage; Devario builds
  x86_64, and the `.deb` is the smaller artifact that uses the system
  WebKitGTK instead of bundling it.

The `.deb` payload is small and fully enumerated:

| Path | Content |
| --- | --- |
| `/usr/bin/unsloth-studio` | 41.7 MB prebuilt Tauri shell (no stripped symbols kept; `!strip`) |
| `/usr/lib/Unsloth/install.sh` | 424 KB per-user environment bootstrap (AGPL-3.0-only) |
| `/usr/share/applications/Unsloth.desktop` | desktop entry (fixed up in `package()`) |
| `/usr/share/icons/hicolor/*/apps/unsloth-studio.png` | 16–512 px icons |
| `/usr/share/polkit-1/actions/ai.unsloth.studio.update.policy` | updater policy (see below) |

Adapted from the AUR `unsloth-desktop-bin` recipe (Sato Ki / C.Schmidpeter,
0.1.926.beta), which verified the tray-icon and Wayland icon-lookup behaviour
below; the older AUR `unsloth-bin` (SelfRef) installs a subset of the same
payload. Both are distinct from the AUR `unsloth` source recipe, which builds
the Python studio + web UI against system packages, and from the PyPI
`unsloth` fine-tuning library.

## First launch: per-user ML environment

The package ships **no models, Python, PyTorch or engines**. On first launch
the app runs `/usr/lib/Unsloth/install.sh`, which builds a per-user environment
under `~/.unsloth/studio` (override with `UNSLOTH_STUDIO_HOME`): it downloads a
pinned uv 0.13.5 from releases.astral.sh, a managed Python, then PyTorch and
the prebuilt inference engines. Everything stays in `$HOME`; no root is needed
and nothing outside `$HOME` is written. The script's apt/sudo paths are gated
behind `command -v apt-get`/`dpkg` and are dead on Devario. `curl` is the one
hard download transport (wget is accepted as a fallback), hence it is in
`depends`. Useful environment options include `UNSLOTH_NO_TORCH`,
`UNSLOTH_SKIP_AUTOSTART`, `UNSLOTH_INSTALL_SYSTEMD` and `UNSLOTH_PYTHON`; see
the script header.

## Runtime dependencies

`depends` covers the binary's `DT_NEEDED` entries (verified with `readelf -d`
on 0.1.929-beta): gtk3/gdk, glib2/gio/gobject, gdk-pixbuf2, cairo, dbus,
libsoup3, webkit2gtk-4.1 (also provides javascriptcoregtk-4.1), gcc-libs and
glibc. Two additions are not visible in `DT_NEEDED`:

- `libayatana-appindicator`: Tauri's `TrayIconBuilder` runs unconditionally in
  app setup and dlopens the indicator library there, panicking before any
  window if it is missing (the deb's own `libappindicator3-1` dependency is
  correct). The ayatana package satisfies the first probe.
- `curl`: required by `install.sh` as noted above.

The deb `Recommends` GStreamer plugins for media playback; they are
`optdepends` here. `git`, `cmake`/`gcc` (source-build llama.cpp instead of the
prebuilt engine), `rocminfo` (AMD gfx detection) and `xdg-utils` (guarded
browser-open in setup) are optional. `amdsmi` would also help AMD detection
but has no Devario recipe yet.

## Desktop entry and updater notes

- Upstream names the entry `Unsloth.desktop` while the Wayland `app_id` is
  `unsloth-studio`; KWin looks up `<app_id>.desktop` for the window icon, so
  the entry is renamed to `unsloth-studio.desktop`. The empty `Categories=`
  key is filled (`Development;Science;`) and search keywords are added.
- The shipped polkit policy authorizes `unsloth-studio
  --install-debian-update` (auth_admin) for the built-in Debian-package
  updater. That path does not apply to Devario; **update this package through
  Shelly**, not the in-app updater. The policy file is kept as upstream ships
  it.

## Licensing

The shipped shell embeds the AGPL Studio frontend and `install.sh` carries
`SPDX-License-Identifier: AGPL-3.0-only`, so the package is declared
AGPL-3.0-only. The upstream repository's Apache-2.0 `LICENSE` covers the
Python fine-tuning library, which this package does not ship (it is downloaded
per-user at setup time).

## Build and install

From this directory:

```sh
shelly build ./PKGBUILD --reviewed
shelly install standard ./unsloth-studio-bin-*.pkg.tar.zst
```

Regenerate `.SRCINFO` after metadata edits with
`printf 'y\n' | shelly build --makesrcinfo PKGBUILD >.SRCINFO`.

## Validation

- 2026-12-04: `.deb` SHA-256 verified against the GitHub release asset digest
  and a local download; payload enumerated; binary linkage checked with
  `readelf -d`; desktop entry, polkit policy and `install.sh` requirements
  inspected.
- `.SRCINFO` generated with Shelly; `shelly build --review-only` passes.
- **Not installed or launched**: no graphical session on the build host, so
  the tray-icon, Wayland icon lookup and first-launch bootstrap are inherited
  from the AUR recipe's verification at 0.1.926.beta and remain to be
  confirmed on a Devario desktop at 0.1.929.beta.