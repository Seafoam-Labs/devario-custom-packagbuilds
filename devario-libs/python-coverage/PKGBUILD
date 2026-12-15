# Maintainer: Felix Yan <felixonmars@archlinux.org>
# Contributor: Clément Démoulins <clement@archivel.fr>
# Contributor: Fazlul Shahriar <fshahriar@gmail.com>

_pkgname=coveragepy
pkgname=python-coverage
pkgver=7.18.0
pkgrel=1
pkgdesc="A tool for measuring code coverage of Python programs"
arch=('x86_64')
url="https://coverage.readthedocs.io/en/latest/"
license=('Apache-2.0')
depends=('glibc' 'python')
makedepends=('git' 'python-build' 'python-installer' 'python-setuptools' 'python-wheel' 'python-pytest' 'python-pytest-xdist' 'python-flaky' 'python-hypothesis')
source=("git+https://github.com/nedbat/coveragepy.git#tag=$pkgver")
sha512sums=('c14c64760446a4d55937bb7fcab6fa874c05a03c88661e3ddc151884ed8f3f130a31b5e2b97d5833e5888e88922f9833b71aadd1a2231132ace3118d2a48e1dc')
b2sums=('c4a013b409a9bc154874a1505de5513c7920b5207d05457ef059f923fddf225da724782d26f5f15d93bf125bab9e2868421c7895930b02fd8f13796371ec1a1b')

prepare() {
  cd $_pkgname
  # Pytest 9.2 requires an integer for assertion verbosity in native TOML config.
  sed -i 's/^verbosity_assertions = "5"$/verbosity_assertions = 5/' pyproject.toml
}

build() {
  cd $_pkgname
  python -m build --wheel --no-isolation
}

check() {
  cd $_pkgname
  python -m venv --system-site-packages test-env
  test-env/bin/python -m installer dist/*.whl
  test-env/bin/python setup.py --quiet build_ext --inplace
  test-env/bin/python tools/igor.py zip_mods
  PATH="$PWD/test-env/bin:$PATH" test-env/bin/python tools/igor.py test_with_core ctrace tests/
}

package() {
  cd $_pkgname
  python -m installer --destdir="$pkgdir" dist/*.whl
}
