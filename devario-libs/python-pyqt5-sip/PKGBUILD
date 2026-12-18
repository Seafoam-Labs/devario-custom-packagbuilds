# Maintainer: Antonio Rojas <arojas@archlinux.org>

pkgname=python-pyqt5-sip
pkgver=12.20.2
pkgrel=1
arch=(x86_64)
pkgdesc='The sip module support for PyQt5'
url='https://riverbankcomputing.com/software/pyqt/intro'
license=(GPL)
depends=(glibc
         python)
makedepends=(python-build
             python-installer
             python-setuptools
             python-wheel)
source=(https://pypi.python.org/packages/source/P/PyQt5-sip/pyqt5_sip-$pkgver.tar.gz)
sha256sums=('c62db22bf7ef3a82e196f01276e103523128b3ebbd5c8240811cb4bc4d609aee')

build() {
  cd pyqt5_sip-$pkgver
  python -m build --wheel --no-isolation
}

package()  {
  cd pyqt5_sip-$pkgver
  python -m installer --destdir="$pkgdir" dist/*.whl
}
