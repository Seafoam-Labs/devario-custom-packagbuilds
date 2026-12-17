# python-platformdirs

Pinned upstream pure-Python wheel from [PyPI](https://pypi.org/project/platformdirs/4.14.9/), verified by SHA-256.
This bootstrap recipe uses python-installer alone to break the dependency cycle
through the already published python-build and python-setuptools packages.
No compiled extension or interpreter-specific bytecode is supplied by the wheel.

Why not build from the tagged source: since 4.14 platformdirs declares
`dynamic = ["readme", "version"]` and its `[build-system].requires` pulls in the
hatch plugins `hatch-fancy-pypi-readme`, `hatch-vcs` and `python-sbom[hatch]`.
`python -m build --no-isolation` therefore fails on unmet build dependencies, and
adding them is not an option — `python-hatch-vcs` needs `python-setuptools-scm`,
which needs `python-setuptools`, which needs this package. `hatch-vcs` is also fed
`version.source = "vcs"`, which cannot resolve a version from a tag archive (no
`.git`). Upstream already ran that full plugin stack when producing the wheel, so
installing it verbatim keeps the `dist-info/sboms/` metadata a source rebuild would
drop. Note the PyPI URL is a per-upload content-hash directory that must be read
from the release metadata; re-read it on every bump, a stale hash path silently
points at an older upload.

See [build order](../../docs/JSONSCHEMA-BUILDS.md).
