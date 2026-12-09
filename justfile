python := "3.14"
pytest_pin := "pytest==9.2.0"
pytest := "uvx --python " + python + " " + pytest_pin

# ty resolves `import pytest` from .venv, not from the ephemeral uvx environment,
# so the type gate needs this once per checkout; `check` depends on it.
venv:
    #!/usr/bin/env bash
    set -euo pipefail
    if [ ! -x .venv/bin/python ]; then
        uv venv --python {{python}}
    fi
    uv pip install --python .venv/bin/python {{pytest_pin}}

check: venv
    #!/usr/bin/env bash
    set -euo pipefail
    ruff check .
    ruff format --check .
    ty check .
    {{pytest}} -q

format:
    ruff format .
    ruff check --fix .

test:
    {{pytest}}
