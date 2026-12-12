#!/usr/bin/env bash
# Run from the checkout with the build tools from the selected lock installed.
set -euo pipefail
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
checkout=$PWD

python -m build --wheel --no-isolation --outdir "$work/dist"
# Cache verified candidates, then let the wheel metadata select the runtime closure.
python -m pip download --require-hashes --only-binary=:all: -r "${1:?requirements file}" --dest "$work/packages"
cd "$work"
python -m venv consumer
python=consumer/bin/python
"$python" -I -m pip install --no-index packages/pip-*.whl
"$python" -I -m pip install --no-index --find-links packages dist/*.whl
"$python" -I -m pip check
"$python" -I "$checkout/tests/test_example.py"
