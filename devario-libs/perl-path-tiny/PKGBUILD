# Maintainer: George Rawlinson <grawlinson@archlinux.org>
# Contributor: Florian Pritz <bluewind@xinu.at>

pkgname=perl-path-tiny
pkgver=0.152
pkgrel=1
pkgdesc='File path utility'
arch=(any)
url='https://github.com/dagolden/Path-Tiny'
license=(Apache-2.0)
depends=(perl)
makedepends=(git)
source=("$pkgname::git+$url#tag=release-$pkgver")
sha512sums=('fe3328798ffc101e25a06d24bd5013774473b5c1c1b351ec70b547f8480e11932926f11792cb6744fc0ceda06436211b4383a880b622754f1da51c5bffcf86e2')
b2sums=('9a92e2b304e31fb9d47fd7a1626162b087ea6787f0cab567bb72b51891798caa65fbfdb03fce99db7f14c1bf245e458d1b9cf580ae1272a91f793e4d999e97dd')
options=(!emptydirs)

build() {
  cd "$pkgname"

  export PERL_MM_USE_DEFAULT=1 PERL_AUTOINSTALL=--skipdeps
  unset PERL5LIB PERL_MM_OPT
  perl Makefile.PL
  make
}

check() {
  cd "$pkgname"

  export PERL_MM_USE_DEFAULT=1
  unset PERL5LIB
  make test
}

package() {
  cd "$pkgname"

  make install INSTALLDIRS=vendor DESTDIR="$pkgdir"
}
# vim:set ts=2 sw=2 et:
