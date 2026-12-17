# zwift-bootstrap-bin

Devario packaging of [zwift-bootstrap](https://github.com/bpauli/zwift-bootstrap),
the unofficial native Linux launcher for Zwift. It installs and updates the
game files directly from the Zwift CDN (CRC-verified, resumable), starts
`ZwiftApp.exe` with system Wine, and bridges Bluetooth LE sensors through
BlueZ and ANT+ sticks through the Linux serial device. No Windows launcher,
.NET or WebView2 is needed in the Wine prefix.

Adapted from the AUR `zwift-bootstrap-bin` recipe; see `DEVARIO-UPSTREAM.json`
for provenance and the list of local changes.

## Zero-intervention design

After installation, launching **Zwift** from the application menu is the only
step. The package automates everything the upstream README otherwise asks the
user to do:

- `wine`, `wine-gecko` and `wine-mono` are hard dependencies; `zwift-start`
  provisions `$XDG_DATA_HOME/zwift-wine` headlessly on first start
  (`wineboot -i`, Windows 10) — no manual prefix setup.
- `zwift-bootstrap-bin.install` applies and verifies `cap_net_admin+ep` on
  `zwift-bootstrap-ble` so BLE sensors connect fast. Do not install with
  `--noscriptlet`. Without the capability the game still works, but sensor
  connections are slow.
- `gst-libav` and `gst-plugins-bad` are hard dependencies for H.264 video
  routes; a Vulkan driver with H.264 decode is hardware-specific
  (`optdepends`). On Intel GPUs the wrapper sets `ANV_VIDEO_DECODE=1`.
- `60-zwift-ant.rules` gives the logged-in user access to Dynastream ANT+
  sticks via udev `uaccess` — no `uucp` group membership needed.

Two things remain inherent to the service, not the packaging:

1. The first launch downloads about 4.8 GiB of proprietary game assets from
   the official CDN (progress window, resumable, no clicks). They cannot be
   bundled in the package. The **Install/Update Zwift** desktop action
   pre-downloads without launching.
2. Zwift is account-bound: one login in the WebKitGTK window on first start.
   The session refreshes automatically afterwards (re-login after 8 days
   idle).

## Building

```sh
shelly build --review-only devario-entertainment/zwift-bootstrap-bin/PKGBUILD
scripts/build_recipe.py --accept-review devario-entertainment/zwift-bootstrap-bin
```

The recipe is a binary repackage: nothing compiles and Wine never runs at
build time. After editing `source=()` files run
`printf 'y\n' | shelly build --updpkgsums PKGBUILD` from the recipe directory;
for metadata-only edits regenerate `.SRCINFO` with
`printf 'y\n' | shelly build --makesrcinfo PKGBUILD > .SRCINFO`.

## Acceptance checklist (real hardware)

- Install the package; confirm `setcap -v cap_net_admin+ep /usr/bin/zwift-bootstrap-ble`.
- Launch from the menu: prefix is created, game downloads, login window appears once.
- Pair a BLE trainer from the in-game pairing screen (BlueZ running, adapter powered).
- ANT+ stick: confirm the logged-in user can open `/dev/serial/by-id/usb-Dynastream_*`.
- Video route: `grep VideoDecoderContext ~/Documents/Zwift/Logs/Log.txt` shows
  `hardware decode supported`.
