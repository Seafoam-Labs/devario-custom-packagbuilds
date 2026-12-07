# moonlight-qt

Imported from Arch at `6.2.0-3` (provenance in `DEVARIO-UPSTREAM.json`), now at
`6.2.0-4` with one deviation: `prepare()` passes `PREFIX=/usr` instead of
`PREFIX="$pkgdir/usr"` and `package()` installs with
`make install INSTALL_ROOT="$pkgdir"`. Source is the release tarball
`MoonlightSrc-6.2.0.tar.gz`, whose SHA-512 matches Arch's.

Arch's recipe bakes `$pkgdir` into the qmake-generated Makefiles, which assumes
`$pkgdir` names the same tree in every stage. That holds for makepkg but not
for Shelly: an isolated build extracts into `/build/work/<pkg>-<hash>/src`
while a `$pkgdir` read outside `package()` resolves under the recipe copy at
`/build/source`, and only `/build/work/<pkg>-<hash>/pkg/<pkgname>` is
archived. The 6.2.0-3 job therefore installed `/usr/bin/moonlight`, the desktop
entry, the icon and the appdata into `/build/source/pkg/moonlight-qt`, exited 0,
and published a 4235-byte package with `installedSize = 0` — installed, but
with nothing in it. `INSTALL_ROOT` is qmake's install-time staging root, so the
destination comes from the `package()`-stage `$pkgdir`. The same trap applies
to any recipe that bakes `$pkgdir` into build output; recipes that touch
`$pkgdir` only inside `package()` are unaffected.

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

Validation: `shelly build --review-only` reports no findings. Running the three
stages against Shelly's isolated layout — sources under `$work/src`, `prepare()`
and `build()` given a `$pkgdir` under the recipe copy, `package()` given the
archived `$work/pkg/moonlight-qt` — builds `/usr/bin/moonlight` and lands it,
with the desktop entry, icon and appdata, in the archived tree (4 files) rather
than the recipe-side one (0 files), which is the 6.2.0-3 behaviour reversed. No
isolated worker build or publication has run.
