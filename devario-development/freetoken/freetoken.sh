#!/bin/sh
# Launcher for the Devario freetoken package.
#
# FreeToken's runtime stack (torch cu130, triton, flashinfer, sglang-kernel)
# is not packaged for system Python, so the engine lives in a per-user venv
# that this launcher creates from the prebuilt wheels bundled under
# /opt/freetoken/dist — on the first run and whenever the package version
# changes. Indexes, pins and the FREETOKEN_HOME wiring mirror upstream's
# install.sh; the venv is always recreated on setup so an upgrade cannot
# inherit a stale torch (uv's wheel cache makes repeats cheap).
DIST=/opt/freetoken/dist
FT_HOME="${FREETOKEN_HOME:-$HOME/.freetoken}"
VENV="$FT_HOME/venv"
VERSION='@@PKGVER@@-@@PKGREL@@'
FLASHINFER='@@FLASHINFER@@'
# Matches the bundled cp312 wheel and upstream install.sh's default; uv
# downloads a managed CPython 3.12 when the system Python is newer.
PYVER=3.12

if [ "$(cat "$FT_HOME/.devario-version" 2>/dev/null)" != "$VERSION" ] ||
	[ ! -x "$VENV/bin/ft" ]; then
	if ! command -v uv >/dev/null 2>&1; then
		echo 'error: freetoken needs uv to set up its venv (package "uv").' >&2
		exit 1
	fi
	mkdir -p "$FT_HOME" || exit 1
	echo "==> Setting up FreeToken $VERSION in $VENV" >&2
	echo "==> First run downloads the CUDA torch stack and flashinfer kernels (several GiB)." >&2
	uv venv "$VENV" --python "$PYVER" --clear || exit 1
	# torch cu130 and flashinfer's prebuilt cubin/jit-cache wheels live
	# outside PyPI. unsafe-best-match keeps the torch index's stale mirrors
	# of common deps (e.g. packaging) from shadowing PyPI.
	uv pip install --python "$VENV" \
		--index-strategy unsafe-best-match \
		--extra-index-url https://download.pytorch.org/whl/cu130 \
		--extra-index-url https://flashinfer.ai/whl \
		--extra-index-url https://flashinfer.ai/whl/cu130 \
		"$DIST/freetoken-@@PKGVER@@-cp312-cp312-manylinux_2_27_x86_64.whl[accel]" \
		"flashinfer-python==$FLASHINFER" \
		"flashinfer-cubin==$FLASHINFER" \
		"flashinfer-jit-cache==$FLASHINFER" \
		"$DIST/freetoken_kernel_cache-@@PKGVER@@+cu130-py3-none-linux_x86_64.whl" || exit 1
	printf '%s\n' "$VERSION" > "$FT_HOME/.devario-version" || exit 1
	# FreeToken Desktop discovers the engine through FREETOKEN_HOME.
	ENV_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/environment.d"
	mkdir -p "$ENV_DIR" &&
		printf 'FREETOKEN_HOME=%s\n' "$FT_HOME" > "$ENV_DIR/50-freetoken.conf"
	if ! command -v nvcc >/dev/null 2>&1 && [ ! -x /opt/cuda/bin/nvcc ]; then
		echo 'note: nvcc not found; the prebuilt kernel caches cover common kernels,' >&2
		echo 'note: but uncovered JIT variants need the cuda package.' >&2
	fi
fi

exec "$VENV/bin/ft" "$@"
