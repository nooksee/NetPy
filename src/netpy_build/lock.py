"""config/pylsp.lock: the packages of the Python plugin's language server, each pinned to one wheel by its sha256.

Left to itself, the Python plugin installs its server's packages (LSP_SPECS below, as PythonUtility.java lists
them) unpinned from PyPI. NetPy makes the server from this lock instead. The build downloads each wheel the lock
names, and pip checks it against its hash (prime). The package carries those wheels. The installer installs
them offline, with the same check. The lock is for Python 3.14 on Linux x86_64, the platform NetPy is for.

`netpy-build lock` writes a new lock from what PyPI serves today, for a deliberate update that is then
committed. Every pip run here sees a throwaway home, no pip configuration and no user site (pip_env).
"""
import hashlib
import os
import re
import subprocess
import tempfile
from pathlib import Path

from .paths import REPO

LOCK = REPO / 'config' / 'pylsp.lock'

# PythonUtility.LSP_DEPS in nooksee/NetPy-Python, branch netpy, at the commit pins.json names.
LSP_SPECS = ['python-lsp-server[all]', 'python-lsp-isort', 'pylsp-mypy', 'pylsp-rope', 'black', 'python-lsp-black',
             'isort', 'pyls-memestra', 'ptpython', 'ipython', 'pytest', 'build', 'pdoc', 'poetry']

ROW = re.compile(r'^([A-Za-z0-9][A-Za-z0-9_.\-]*)==([^\s\\]+) \\\n    --hash=sha256:([0-9a-f]{64})$', re.M)

HEADER = """\
# NetPy: the Python plugin's language server, pinned. One wheel per package, each checked by its sha256.
# For Python 3.14 on Linux x86_64. Written by `netpy-build lock`; used by `netpy-build prime` and install.sh
# (pip install --no-index --require-hashes --no-deps -r pylsp.lock). Do not edit by hand.
"""


def norm(name: str) -> str:
    return re.sub(r'[-_.]+', '-', name).lower()


def pip_env(home) -> dict:
    """An environment in which pip sees no user or system configuration and no user site."""
    return {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'LANG': os.environ.get('LANG', 'C.UTF-8'),
            'PIP_CONFIG_FILE': os.devnull, 'PYTHONNOUSERSITE': '1', 'PIP_DISABLE_PIP_VERSION_CHECK': '1',
            'PIP_NO_INPUT': '1'}


def read(path=LOCK) -> list:
    """[(name, version, sha256)], refusing any text this module would not have written."""
    text = Path(path).read_text()
    rows = ROW.findall(text)
    body = [l for l in text.splitlines() if l.strip() and not l.startswith('#')]
    if not rows or len(body) != 2 * len(rows):
        raise SystemExit('refused: %s is not a lock written by netpy-build lock' % path)
    names = [norm(r[0]) for r in rows]
    if len(set(names)) != len(names):
        raise SystemExit('refused: %s names a package twice' % path)
    return rows


def render(freeze_text: str, wheel_dir: Path) -> str:
    """The lock text for a `pip freeze --all` listing and a folder holding exactly one wheel per line of it."""
    files = {}
    for f in Path(wheel_dir).glob('*.whl'):
        parts = f.name[:-4].split('-')
        files.setdefault((norm(parts[0]), parts[1]), []).append(f)
    out, used = [HEADER], set()
    for line in sorted(l.strip() for l in freeze_text.splitlines() if l.strip()):
        m = re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9_.\-]*)==(\S+)', line)
        if not m:
            raise SystemExit('refused: not an exact pin: %s' % line)
        hit = files.get((norm(m.group(1)), m.group(2)), [])
        if len(hit) != 1:
            raise SystemExit('refused: %s has %d wheels, not one' % (line, len(hit)))
        used.add(hit[0])
        out.append('%s==%s \\\n    --hash=sha256:%s\n' % (m.group(1), m.group(2), hashlib.sha256(hit[0].read_bytes()).hexdigest()))
    extra = sorted(f.name for fs in files.values() for f in fs if f not in used)
    if extra:
        raise SystemExit('refused: wheels that the listing does not name: ' + ', '.join(extra))
    return ''.join(out)


def download(python: str, lock_path: Path, dest: Path, home: Path) -> list:
    """Download each wheel the lock names into dest; pip checks every hash. Returns the wheel paths."""
    dest.mkdir(parents=True, exist_ok=True)
    subprocess.run([python, '-m', 'pip', '--isolated', 'download', '--no-cache-dir', '--quiet', '--require-hashes',
                    '--no-deps', '--only-binary=:all:', '-r', str(lock_path), '-d', str(dest)],
                   env=pip_env(home), check=True)
    rows = read(lock_path)
    wheels = sorted(dest.glob('*.whl'))
    got = {}
    for w in wheels:
        parts = w.name[:-4].split('-')
        got[(norm(parts[0]), parts[1])] = hashlib.sha256(w.read_bytes()).hexdigest()
    for name, version, sha in rows:
        if got.get((norm(name), version)) != sha:
            raise SystemExit('refused: no wheel matching %s==%s by its hash in %s' % (name, version, dest))
    if len(wheels) != len(rows):
        raise SystemExit('refused: %d wheels for %d locked packages in %s' % (len(wheels), len(rows), dest))
    return wheels


def tool_python(home: Path) -> str:
    """A Python 3.14 with pip, in a throwaway environment under home (python3 -m venv, pip from ensurepip)."""
    venv = home / 'tool-venv'
    if not (venv / 'bin' / 'python').exists():
        subprocess.run(['python3', '-m', 'venv', str(venv)], env=pip_env(home), check=True)
    py = str(venv / 'bin' / 'python')
    v = subprocess.run([py, '-c', 'import sys; print("%d.%d" % sys.version_info[:2])'], capture_output=True, text=True).stdout.strip()
    if v != '3.14':
        raise SystemExit('refused: the lock is for Python 3.14; python3 here is %s' % v)
    return py


def make(out: Path = LOCK) -> str:
    """Install LSP_SPECS from PyPI into a throwaway environment, then lock exactly what was installed."""
    with tempfile.TemporaryDirectory(prefix='netpy-lock-') as t:
        home = Path(t)
        py = tool_python(home)
        venv = home / 'server'
        subprocess.run([py, '-m', 'venv', str(venv)], env=pip_env(home), check=True)
        spy = str(venv / 'bin' / 'python')
        subprocess.run([spy, '-m', 'pip', '--isolated', 'install', '--no-cache-dir', '--quiet', '--upgrade', 'pip']
                       + LSP_SPECS, env=pip_env(home), check=True)
        freeze = subprocess.run([spy, '-m', 'pip', '--isolated', 'freeze', '--all'], env=pip_env(home), check=True,
                                capture_output=True, text=True).stdout
        (home / 'freeze.txt').write_text(freeze)
        subprocess.run([spy, '-m', 'pip', '--isolated', 'download', '--no-cache-dir', '--quiet', '--no-deps',
                        '--only-binary=:all:', '-r', str(home / 'freeze.txt'), '-d', str(home / 'wheels')],
                       env=pip_env(home), check=True)
        text = render(freeze, home / 'wheels')
    Path(out).write_text(text)
    return text
