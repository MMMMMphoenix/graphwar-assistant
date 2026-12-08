#!/bin/sh
# Portable launcher for the local knowledge base.
#
#   ./kb.sh brief
#   ./kb.sh plan "改 MLP 推理"
#   ./kb.sh            # no args -> MCP stdio server
#
# Finds a Python 3.10+ interpreter (KB_PYTHON, py -3, python3, python) and runs
# from the repository root so `python -m kb` resolves.

set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
cd "$root"

check_python() {
    "$@" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1
}

if [ -n "${KB_PYTHON:-}" ]; then
    if check_python "$KB_PYTHON"; then
        exec "$KB_PYTHON" -m kb ${1+"$@"}
    fi
    echo "kb: KB_PYTHON 不是可用的 Python 3.10+: $KB_PYTHON" >&2
    exit 2
fi

for candidate in "py -3" "python3" "python"; do
    # shellcheck disable=SC2086
    if check_python $candidate; then
        # shellcheck disable=SC2086
        exec $candidate -m kb ${1+"$@"}
    fi
done

echo "kb: 找不到 Python 3.10+。安装 Python 或用 KB_PYTHON 指定解释器路径。" >&2
exit 2
