#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export MPLBACKEND=Agg OPENBLAS_NUM_THREADS=1 PYTHONDONTWRITEBYTECODE=1
export MPLCONFIGDIR="$PWD/engine/cache/matplotlib"
unset PYTHONPATH PYTHONHOME
export PIP_DEFAULT_TIMEOUT="${PIP_DEFAULT_TIMEOUT:-120}" PIP_RETRIES="${PIP_RETRIES:-5}"
export UV_HTTP_TIMEOUT="${UV_HTTP_TIMEOUT:-120}"
if [[ ${1:-} == online ]]; then exec bash .devcontainer/online.sh; fi
p=.venv/bin/python
if command -v uv >/dev/null; then
    if [[ ! -x $p ]]; then uv venv --python 3.10 .venv; fi
    installer=(uv pip install --python "$p")
else
    if [[ ! -x $p ]]; then
        python_bin="${PYTHON:-python3.10}"
        "$python_bin" -m venv .venv
    fi
    installer=("$p" -m pip install)
fi
"$p" -c 'import sys; assert sys.version_info[:2]==(3,10), "Python 3.10 required"'
if ! cmp -s requirements.txt .venv/installed.txt; then
    "${installer[@]}" -r requirements.txt
    cp requirements.txt .venv/installed.txt
fi
case "${1:-web}" in
    setup) exec "$p" engine/build.py ;;
    run) shift; exec "$p" engine/run_local.py "$@" ;;
    test)
        "$p" engine/build.py
        log=$(mktemp)
        trap 'rm -f "$log"' EXIT
        "$p" engine/run_local.py >"$log" 2>&1 || { tail -40 "$log"; exit 1; }
        export V1_RESULT="$(sed -n 's/^OUTPUT_DIR=//p' "$log")"
        echo "Verified example at $V1_RESULT"
        (cd engine && ../.venv/bin/python -m unittest -v test_environment test_v1)
        ;;
    web) if (($#)); then shift; fi; exec "$p" web/server.py "$@" ;;
    *) echo "Usage: ./start.sh [web [--port 8765] | online | setup | run | test]" >&2; exit 2 ;;
esac
