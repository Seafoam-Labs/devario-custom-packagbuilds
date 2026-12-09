pytest := "uvx --python 3.14 pytest==9.2.0"

check:
    #!/usr/bin/env bash
    set -euo pipefail
    ruff check .
    ruff format --check .
    ty check .
    fish_indent --check scripts/*.fish
    for f in scripts/*.fish; do fish --no-execute "$f"; done
    {{pytest}} -q

format:
    ruff format .
    ruff check --fix .
    fish_indent --write scripts/*.fish

test:
    {{pytest}}