# sdl2_ttf

Imported whole from Arch at `2.24.0-2` (provenance in `DEVARIO-UPSTREAM.json`),
without deviation. Source is a signed release tarball, key
`1528635D8053A57F77D1E08630A59377A7763BE6` (Sam Lantinga), exported under
`keys/pgp/`; import it before an isolated build with
`gpg --import keys/pgp/*.asc`. The archive's `freetype-pkgconfig.patch` is not
listed in `source=()` and is not applied.

`depends` names `sdl2`, provided by `devario-core/sdl2-compat`
(`sdl2=2.32.74`); `freetype2` and `harfbuzz` resolve from `devario-core`.
Consumer: `devario-gaming/moonlight-qt` links `SDL2_ttf`.

Validation: built with `shelly build --no-check --nosign` from the recipe after
importing the exported key into the user keyring; Shelly verified the release
tarball signature. The package installs `libSDL2_ttf-2.0.so.0`, its linker
symlink, the SDL2 header and `SDL2_ttf.pc`. No isolated worker build or
publication has run.
