# Maintainer: Johannes Löthberg <johannes@kyriasis.com>
# Maintainer: George Rawlinson <grawlinson@archlinux.org>
# Contributor: Sergej Pupykin <pupykin.s+arch@gmail.com>
# Contributor:  hydro <hydro@freenet.de>

pkgname=libmediainfo
pkgver=26.12
pkgrel=1
pkgdesc='Shared library for MediaInfo'
arch=(x86_64)
url='https://mediaarea.net'
license=(BSD-2-Clause)
depends=(
  glibc
  curl
  glib2
  libmms
  libzen
  libgcc
  libstdc++
  tinyxml2
  graphviz
  zlib
)
source=("$pkgname-$pkgver.tar.xz::https://mediaarea.net/download/source/libmediainfo/$pkgver/libmediainfo_$pkgver.tar.xz")
sha512sums=('2410ca2c158a3c92c3dbfb4a8b706f2ecd8c94d524b66c9fba514621d2a8d99e08b1e2872c8caab64aebe08eaeafd0e132f44c3d0b17bb88e264bdfe5e0df5de')
b2sums=('45a116dcf5c40e1e67abefdc13935c92034d564221289b7ab9399e6c5a7a8b08945e1c38da35ae2d184fd1b8ab5caa418cc445e9145753453a7109c0d07655ab')

build() {
  cd MediaInfoLib/Project/GNU/Library

  ./autogen.sh

  ./configure \
    --prefix=/usr \
    --enable-shared \
    --disable-static \
    --with-libcurl \
    --with-libmms \
    --with-libtinyxml2 \
    --with-graphviz

  make
}

package() {
  cd MediaInfoLib/Project/GNU/Library

  make DESTDIR="$pkgdir" install

  # license
  install -vDm644 -t "$pkgdir/usr/share/licenses/$pkgname" "$srcdir/MediaInfoLib/LICENSE"
}
