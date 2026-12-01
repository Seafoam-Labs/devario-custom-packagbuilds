# Maintainer: Levente Polyak <anthraxx[at]archlinux[dot]org>
# Contributor: Anatol Pomozov <anatol.pomozov@gmail.com>

pkgname=cmocka
pkgver=2.0.3
pkgrel=1
pkgdesc='Elegant unit testing framework for C with support for mock objects'
arch=('x86_64')
url='https://cmocka.org/'
license=('Apache-2.0')
depends=('glibc')
makedepends=('cmake')
options=('!lto')
source=("https://cmocka.org/files/${pkgver%.*}/cmocka-${pkgver}.tar.xz"{,.asc})
sha512sums=('22c2cf398ab13679c810b8528de6efbac30e9cf724004e55f0c40c42f9e25b439e543b18a335bd4bda3a5a4085a45aaa8a9191babb8068f2e5d1b36ff0520d99'
            'SKIP')
validpgpkeys=('8DFF53E18F2ABC8D8F3C92237EE0FC4DCC014E3D') # Andreas Schneider <asn@cryptomilk.org>

build() {
  cmake -S ${pkgname}-${pkgver} -B build \
    -DCMAKE_BUILD_TYPE=None \
    -DCMAKE_INSTALL_PREFIX=/usr \
    -Wno-dev \
    -DUNIT_TESTING=ON
  cmake --build build
}

check() {
  ctest --test-dir build --output-on-failure
}

package() {
  DESTDIR="${pkgdir}" cmake --install build
}
