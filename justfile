pytest := "uvx --python 3.14 pytest==9.2.0"

check:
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
