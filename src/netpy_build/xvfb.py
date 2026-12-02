"""A private, invisible X display for builds and trial starts."""
import contextlib
import os
import shutil
import subprocess
import time
from pathlib import Path


def program() -> str:
    x = os.environ.get('NETPY_XVFB') or shutil.which('Xvfb')
    if not x or not os.access(x, os.X_OK):
        raise SystemExit('refused: no Xvfb (install the xvfb package, or set NETPY_XVFB)')
    return x


@contextlib.contextmanager
def display(start: int = 90):
    x = program()
    n = start
    while Path('/tmp/.X11-unix/X%d' % n).exists():
        n += 1
    p = subprocess.Popen([x, ':%d' % n, '-screen', '0', '1600x1200x24', '-nolisten', 'tcp', '-ac'],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(40):
            if Path('/tmp/.X11-unix/X%d' % n).exists():
                break
            time.sleep(0.15)
        else:
            raise SystemExit('the virtual display did not start')
        yield ':%d' % n
    finally:
        p.terminate()
        try:
            p.wait(5)
        except subprocess.TimeoutExpired:
            p.kill()
