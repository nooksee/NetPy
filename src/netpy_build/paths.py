"""Where the build reads and writes.

REPO   the checkout (pins.json, config/, installer/, defaults/, README, LICENSE, NOTICE): $NETPY_REPO, or the
       checkout this package sits in (src/netpy_build), which an editable install or ./build.sh gives
WORK   the work folder, outside the checkout so an IDE does not scan it:
       $NETPY_WORK, or $XDG_CACHE_HOME/netpy-build, or ~/.cache/netpy-build
         cache/   checked downloads, the build JDK and Maven, Maven's repository, the plugin sources
         build/   the plugins built, the planned module set, the package tree, trial and test folders
DIST   REPO/dist: the packed release and its .sha256
"""
import os
from pathlib import Path

REPO = Path(os.environ.get('NETPY_REPO') or Path(__file__).resolve().parents[2]).resolve()
DATA = Path(__file__).resolve().parent / 'data'


def work() -> Path:
    if os.environ.get('NETPY_WORK'):
        return Path(os.environ['NETPY_WORK']).resolve()
    base = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache')
    return (base / 'netpy-build').resolve()


def cache() -> Path:
    return work() / 'cache'


def build() -> Path:
    return work() / 'build'


def dist() -> Path:
    return REPO / 'dist'


def check_checkout() -> None:
    for need in ('pins.json', 'config/base-modules.txt', 'installer/install.sh', 'defaults/config'):
        if not (REPO / need).exists():
            raise SystemExit('refused: %s is not a NetPy checkout (no %s)' % (REPO, need))
