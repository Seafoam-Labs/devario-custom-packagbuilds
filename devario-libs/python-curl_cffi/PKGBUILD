# Maintainer: George Rawlinson <grawlinson@archlinux.org>

pkgname=python-curl_cffi
pkgver=0.17.1
_curl_version=curl-8_23_0
_curl_impersonate_version=2.4.2
pkgrel=1
pkgdesc='Python FFI binding for curl-impersonate'
arch=(x86_64)
url='https://github.com/lexiforest/curl_cffi'
license=(MIT)
depends=(
  glibc
	"curl-impersonate=${_curl_impersonate_version}"
	python
	python-certifi
	python-cffi
	python-eventlet
	python-gevent
	python-typing_extensions
  python-rich
)
makedepends=(
  git
	python-build
	python-installer
	python-setuptools
	python-wheel
	python-python-multipart
	unzip
)
optdepends=(
  'python-orjson: speed and memory optimized JSON parsing'
  'python-markdownify'
  'python-lxml-html-clean'
  'python-readability-lxml'
)
source=(
	"$pkgname::git+$url#tag=v$pkgver"
  "${_curl_version}.tar.gz::https://github.com/curl/curl/archive/${_curl_version}.tar.gz"
  "curl-impersonate::git+https://github.com/lexiforest/curl-impersonate#tag=v${_curl_impersonate_version}"
	use-system-curl-impersonate.patch
  no-download.patch
)
sha512sums=('61130f3b46080284f0c311fcfc19dfaaaf113ead56c421ed0ddde7d41831dcedeacbd0716143300a6de7eda2ea993eb5e5c2eaeadf18e2f2cd92a3248bb921c1'
            'e1003f374675a6ae50463995a6c705208c4247120093f1fcccf030847161235b3dfc0e40927114ccbc5b4530893990ccb96ec15400ffe4bcb275d26a0499f10e'
            'e2c9c3c19e954e561f42aa873818c1fd799f270d5a33e3a2034c53610fdb10d26ea723991db1b78a56a88c478d86daab3bcd2528010511a86c8209dfea9e4b06'
            'aba63b165c8a4755898663acc41ee4a5d785ace5d7728a23ad9cd864b770f9917655baa86c2e60c6b9070ea46165d4ce0b0c48b1bd90356a4dca8586d175565c'
            '64b432b1509ce114c5a92a9b9c9f09a5c5ff701bb3a18e6ff29811b101407c60983c56156e4959e28f4c35849c67757c0867b3cb0bcb2b9509d8ab0312678c0b')
b2sums=('3bea867696086d3c3bae9970d8745075fc9a04da962710fa631e2e9ca75981289e111d620df9f3fe17df042af55dc87b56f24869917dc21bb73813620e77bbd7'
        '1093af533a85ee0f5d63f3b60840ccb18e88db6bf0c5eddf313e126109ad7d9e1afbd9f0e25a60f327f94bf4600c387d5420cabc857609af69cea2da3f113d3e'
        'e82819677577e6b99628536f579d23dd93fbc2d47a778403a34ef2a3cb2b9a19c6f3ef1b379bcec9cd3731da9cb4dcda414b32e1bd0d048ea3b11b63ba4bf11e'
        '1e89e8a049ddcb6e27478b6938c7b4793eeb28d3e0f18577d211a3ed0fcd41e4c45cc014a00aadffb99bdf6eca21184c3d304b12e50f6257f8aa2f008b48d17c'
        '7990e802d67809c1940f23a9f449a44f6b4595089f2c52f4d5f41a9a10e78a137753af1217b2142c933fb843491e0daff2e0c8e4d2dc103f114582f5c1d87075')

prepare() {
  cd "$pkgname"

  # use system curl-impersonate
  patch -p1 -i "$srcdir/use-system-curl-impersonate.patch"

  # shuffle around dependencies to match folder structure expected in Makefile
  mv "$srcdir/curl-${_curl_version}" "${_curl_version}"
  mv "$srcdir/curl-impersonate" "curl-impersonate-${_curl_impersonate_version}"

  # patch Makefile for file verification
  patch -p1 -i "$srcdir/no-download.patch"
  sed \
    -e "s/@CURL_IMPERSONATE_VERSION@/${_curl_impersonate_version}/" \
    -e "s/@CURL_VERSION@/${_curl_version}/" \
    -i Makefile \
    -i scripts/build.py

  make preprocess
}

build() {
  cd "$pkgname"

  python -m build --wheel --no-isolation
}

package() {
  cd "$pkgname"

  python -m installer --destdir="$pkgdir" dist/*.whl

  # license
  install -vDm644 -t "$pkgdir/usr/share/licenses/$pkgname" LICENSE
}
