# Maintainer: Felix Yan <felixonmars@archlinux.org>
# Maintainer: Daniel M. Capella <polyzen@archlinux.org>
# Contributor: Sergej Pupykin <pupykin.s+arch@gmail.com>
# Contributor: Angel 'angvp' Velasquez <angvp[at]archlinux.com.ve>

pkgname=python-pycurl
pkgver=7.49.1
pkgrel=1
pkgdesc="A Python 3.x interface to libcurl"
arch=('x86_64')
url="https://github.com/pycurl/pycurl"
license=('LGPL-2.1-only' 'MIT')
depends=('curl' 'glibc' 'openssl' 'python')
makedepends=('git' 'python-build' 'python-installer' 'python-setuptools' 'python-wheel')
checkdepends=('python-flaky' 'python-flask' 'python-numpy' 'python-paramiko' 'python-pytest' 'python-pytest-run-parallel' 'python-pytest-timeout' 'python-websockets' 'vsftpd')
source=("git+https://github.com/pycurl/pycurl.git#tag=v$pkgver")
sha512sums=('cf96264940be6e0e3f09061794fe43a2fbbadd57a4dfa334a3adfe5745ce4bc0fb14568e290bc2bcfaebdecf7c123b607010c3cc278b22f69e8f35141bd95365')

build() {
  cd pycurl
  # the unified source release builds (see PYCURL_RELEASE=1 in Makefile) do not work with tests
  python -m build --wheel --no-isolation
  # needed for tests
  make -C tests/fake-curl/libcurl
}

check() {
  local site_packages=$(python -c "import site; print(site.getsitepackages()[0])")

  cd pycurl
  python -m installer --destdir=test_dir dist/*.whl
  export PYTHONPATH="$PWD/test_dir/$site_packages:$PYTHONPATH"
  PYCURL_VSFTPD_PATH=vsftpd ./tests/run.sh -vv
}

package() {
  cd pycurl
  python -m installer --destdir="$pkgdir" dist/*.whl
  install -Dm644 COPYING-MIT -t "$pkgdir"/usr/share/licenses/$pkgname/
}
