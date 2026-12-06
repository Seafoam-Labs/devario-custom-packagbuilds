# moonlight-qt

Imported whole from Arch at `6.2.0-3` (provenance in `DEVARIO-UPSTREAM.json`),
without deviation. Source is the release tarball `MoonlightSrc-6.2.0.tar.gz`,
whose SHA-512 matches Arch's.

`depends` names `sdl2`, which `devario-core/sdl2-compat` provides
(`sdl2=2.32.74`) and whose package also installs the `sdl2.pc` shim that
`app.pro` probes for. `sdl2_ttf`, required through `SDL2_ttf`, had no recipe
and no published provider in the fourteen repositories, so
[`devario-libs/sdl2_ttf`](../../devario-libs/sdl2_ttf/PKGBUILD) is imported
with this recipe. The Qt 6 modules, `ffmpeg` and `vulkan-headers` resolve
from `devario-core`; `ffmpeg`'s and `qt6-base`'s depends transitively supply
the libva, libvdpau, libdrm, libplacebo, opus, OpenSSL, X11 and Wayland
pkg-config probes that `app.pro` enables when their headers are present. The
`optdepends` providers (`intel-media-driver`, `libva-intel-driver`) are not
packaged here.

Validation: `shelly build --review-only` reports no findings. A full
`qmake6`/`make release`/`make install` ran on the host against the release
tarball, with the locally built `sdl2_ttf` and Vulkan headers supplied from a
scratch prefix; every optional renderer probe (libva, libvdpau, libdrm,
libplacebo, Wayland, X11, OpenSSL, opus) enabled, and the install laid down
`/usr/bin/moonlight` with its desktop entry, icon and appdata. No isolated
worker build or publication has run.
