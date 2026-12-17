# Maintainer: Johannes Löthberg <johannes@kyriasis.com>
# Maintainer: Caleb Maclennan <caleb@alerque.com>
# Contributor: Daniel M. Capella <polyzen@archlinux.org>
# Contributor: eolianoe <eolianoe [at] gmail [DoT] com>
# Contributor: Romain Schmitz <slopjong .at. slopjong .dot. de>

pkgname=python-sphinx_rtd_theme
_name=${pkgname/python-/}
pkgver=3.1.1
pkgrel=1
pkgdesc='Read the Docs theme for Sphinx'
arch=('any')
url=https://github.com/readthedocs/sphinx_rtd_theme
license=('MIT')
depends=('python' 'python-sphinx' 'python-sphinxcontrib-jquery')
makedepends=('git' 'python-setuptools-scm' 'python-build' 'python-installer' 'python-wheel')
source=("git+$url.git#tag=$pkgver")
sha256sums=('9ab352bcdacdce0aa3dd007529f0a49968be66b59341eb0e28969e810855df9f')
b2sums=('93deecd7e895fd8f22c832041ae08ba9be175a73ec2896dd3375769f16f5728d9bff9f0b394d73c5ecab686c4666a0e5552594dac9f88262f7d97c37d913b6b5')

prepare() {
  cd $_name
  sed -i 's/,<9//' setup.cfg
  sed -i 's/<0.22//' setup.cfg
}

build() {
  cd $_name
  python -m build --wheel --no-isolation
}

package() {
  cd $_name
  python -m installer --destdir="$pkgdir" dist/*.whl
  install -Dm644 -t "$pkgdir"/usr/share/licenses/$pkgname LICENSE
}

# vim:set ts=2 sw=2 et:
