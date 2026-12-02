#!/usr/bin/env bash
# Build NetPy from pins.json, start to end, and test it: the same as `netpy-build all`.
#
#   ./build.sh            every step, into a fresh build folder
#   ./build.sh STEP       one step: fetch, toolchain, plugins, plan, assemble, prime, test, pack (or lock)
#
# Needs on the build machine: bash, git, Python 3.14 with venv (python3, python3-venv), unzip, tar, Xvfb (the
# xvfb package, or NETPY_XVFB=/path/to/Xvfb), the network, and gpg if nb-javac's Apache signature is to be
# checked too. Nothing is installed on the build machine. Work folders are outside the checkout:
# $NETPY_WORK, or ~/.cache/netpy-build. The release lands in dist/.
set -euo pipefail
REPO=$(cd "$(dirname "$0")" && pwd)
# -I keeps the user's site and PYTHON* variables out; the package is put on the path by hand instead
exec python3 -I -B -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from netpy_build.cli import main; sys.exit(main())' \
  "$REPO/src" "${@:-all}"
