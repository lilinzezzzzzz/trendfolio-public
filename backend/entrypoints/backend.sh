#!/bin/sh
set -eu
script_dir=$(CDPATH= cd "$(dirname "$0")" && pwd)
project_dir=$(CDPATH= cd "$script_dir/../.." && pwd)
if [ ! -x "$project_dir/backend/.venv/bin/python" ]; then
    echo "Install backend dependencies first: uv sync --directory backend --frozen" >&2
    exit 1
fi
exec uv --no-cache run --no-sync --frozen --directory "$project_dir/backend" python "$@"
