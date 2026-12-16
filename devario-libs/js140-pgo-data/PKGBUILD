# Maintainer: Jan Alexander Steffens (heftig) <heftig@archlinux.org>

pkgname=js140-pgo-data
pkgver=140.17.0
pkgrel=2
pkgdesc="PGO profile used to build js140"
url="https://spidermonkey.dev/"
arch=(x86_64)
license=(MPL-2.0)
makedepends=(
  cbindgen
  clang
  lld
  llvm
  python
  readline
  rust
  zip
  zlib
)
options=(
  !lto
)
_relver=${pkgver}esr
source=(
  https://archive.mozilla.org/pub/firefox/releases/$_relver/source/firefox-$_relver.source.tar.xz{,.asc}
  https://github.com/mozilla/perf-automation/releases/download/V1/web-tooling-benchmark-b2ac25c897c9.zip

  # https://discourse.gnome.org/t/gnome-49-to-depend-on-spidermonkey-140/30470
  0001-Bug-1973994-mozjs-140.pc-does-not-contain-DXP_UNIX-o.patch

  # Fix build with Python 3.14
  0002-Bug-1969769-Change-uses-of-ast.Str-with-ast.Constant.patch
  0003-Bug-1983713-Use-non-deprecated-ast-value.-r-firefox-.patch
  0004-Bug-1983736-Patch-jsonschema-to-work-with-Python-3.1.patch
  0005-Bug-1993797-Fix-AST-parsing-in-DecoratorVisitor-for-.patch
)
validpgpkeys=(
  # Mozilla Software Releases <release@mozilla.com>
  # https://blog.mozilla.org/security/2025/04/01/updated-gpg-key-for-signing-firefox-releases-2/
  14F26682D0916CDD81E37B6D61B7B526D98F0353
)
sha256sums=('4d6ed3b18b2069c55bab12d8ba95da6013ac0b036d8a031df8b9f39a25d05c33'
            'SKIP'
            '93b0b51df0cec3ca9bfa0bdf81d782306dcf18532e39b3ff3180409125daaff1'
            'b5178a7b8a603b645cbae61467f3fa1fef6e9f34c90e4a22faf4ea2152a50fba'
            '941db682a37888582eb1608b936d57c73d7ce4377f4831c73cabb56745734013'
            'a8ed1bf4a0e17118fe6e11b33840d9a2ab7023deb377c44d23a51f9daad06d1e'
            '5173051257f4fd8ed7c0811f01126a6a0f17c9ab6e561b4e0a89cc67509ccdc5'
            'ab43fa4fc086926e03bb0fcd2e7a0fac16a9f498461661951d043dc2ba41ca33')
b2sums=('b317814f3baa1b188fce53d657530fbed9543f248817f7ce342f79b3a9294b6dab10f8433be3ba5c0b369768633da1ad324fb3a1f0927fb5c57f611847f12051'
        'SKIP'
        'c8da70a84dfb29d71b54640fe9fd99c2102a9a1e605e6fa5c9f192ef2cb8c95a0451d6302ac02e017e054974c26e1167d245b9d93caa99fff71bfba91524ecd2'
        '89f39bd3ef2ca4894d98f860c2296b2afa58e4fe8c68ddb816a0684cc0db3a8e0deec71af5d214fb3ae40f6ad963aefef02d6b71071c41b9b55752c7cf791a9c'
        'dac1b03aadcde42f9ebdfc91e2806a35a2ab78e0c7f1b15bbfb5970700f4d9db34ee1b561470baee4ac1cb3f42a946a01f5afabb53d8ce92a497382b90e21552'
        'ae4d401c7375737b394654ab6d7cb9e61e34013f583ef05c57e74c6f6e9700ed6787afb83fab88e826e0f086e5e079258f0c1cdddf89b3e792ff67611e781052'
        'e2421669901b4549700ec5abccd07a169fe0a3d2c5ddadecf55bc911f68df64ce6154431f01e1ad16c4af0299b029f6df787bf74b3070fece270cec9b74c907d'
        '3d51383d407f7d9c5da8df55899e2ff6a0fdbbf07583af0e06c8bcefda73b1fcecd89ffea52f822ae605a14d498f11b0e492b686ad711d0e3dc97a2c601fdaa0')

prepare() {
  mkdir mozbuild
  cd firefox-$pkgver

  local src
  for src in "${source[@]}"; do
    src="${src%%::*}"
    src="${src##*/}"
    src="${src%.zst}"
    [[ $src = *.patch ]] || continue
    echo "Applying patch $src..."
    patch -Np1 < "../$src"
  done

  cat >.mozconfig <<END
ac_add_options --enable-application=js
mk_add_options MOZ_OBJDIR=${PWD@Q}/obj

ac_add_options --prefix=/usr
ac_add_options --enable-release
ac_add_options --enable-hardening
ac_add_options --enable-optimize
ac_add_options --enable-rust-simd
ac_add_options --enable-linker=lld
ac_add_options --disable-bootstrap
ac_add_options --disable-debug
ac_add_options --disable-jemalloc
ac_add_options --disable-strip

# System libraries
ac_add_options --with-system-zlib
ac_add_options --without-system-icu

# Features
ac_add_options --enable-readline
ac_add_options --enable-shared-js
ac_add_options --enable-tests
ac_add_options --with-intl-api

# PGO
ac_add_options --enable-profile-generate=cross
END

  # Add missing benchmarks
  ln -sr js/src/octane ../web-tooling-benchmark -t third_party/webkit/PerformanceTests
}

build() {
  cd firefox-$pkgver

  export MACH_BUILD_PYTHON_NATIVE_PACKAGE_SOURCE=pip
  export MOZBUILD_STATE_PATH="$srcdir/mozbuild"
  export MOZ_BUILD_DATE="$(date -u${SOURCE_DATE_EPOCH:+d @$SOURCE_DATE_EPOCH} +%Y%m%d%H%M%S)"
  export MOZ_NOSPAM=1

  # malloc_usable_size is used in various parts of the codebase
  CFLAGS="${CFLAGS/_FORTIFY_SOURCE=3/_FORTIFY_SOURCE=2}"
  CXXFLAGS="${CXXFLAGS/_FORTIFY_SOURCE=3/_FORTIFY_SOURCE=2}"

  ./mach build --priority normal

  export LLVM_PROFILE_FILE="$PWD/js-%p-%m.profraw"

  ./mach jsshell-bench ares6
  ./mach jsshell-bench octane
  ./mach jsshell-bench six-speed
  ./mach jsshell-bench sunspider
  ./mach jsshell-bench web-tooling-benchmark

  llvm-profdata merge -o merged.profdata ./*.profraw
}

package() {
  cd firefox-$pkgver
  install -Dm644 merged.profdata -t "$pkgdir/usr/lib/pgo-data/js140"
}

# vim:set sw=2 sts=-1 et:
