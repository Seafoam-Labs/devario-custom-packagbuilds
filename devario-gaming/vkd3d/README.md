# vkd3d

Based on Arch's `2.1-1` packaging (provenance in `DEVARIO-UPSTREAM.json`),
with `pkgver` advanced to upstream `2.2`. Source is a signed git tag, key
`277EB71D1BEBFC86E0E14983C380B588AA8A1D1C`, Henri Verbeet, exported under
`keys/pgp/`; import it before an isolated build with
`gpg --import keys/pgp/*.asc`. Split outputs: `vkd3d`, `vkd3d-docs`.

`devario-gaming/quark` needs this package: quark-wayland's `d3dcompiler_47`
compiles HLSL through the system's `libvkd3d-shader.so.1` at run time, and its
build reads the library through the `libvkd3d-shader` pkg-config file.

Dependency notes at import time (2026-11-30, live databases):

  - `doxygen`, `graphviz`, `mesa`, `perl`, `spirv-headers`, `vulkan-headers`,
    `vulkan-icd-loader`, `xcb-util-keysyms`, `xorgproto`, and the runtime
    `spirv-tools` resolve from `devario-core`.
  - `perl-json` resolves from `devario-libs`.
  - `wine` resolves from `devario-gaming`; it supplies `widl` for the generated
    headers.

Validation: `shelly build --review-only` on the host; no isolated worker build
has run, so the build itself is unverified here.
