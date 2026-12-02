"""Has the Python plugin finished installing its language server into an environment?

missing() names the packages of the plugin's LSP_DEPS (PythonUtility.java in nooksee/NetPy-Python, branch netpy,
at the commit pins.json names) that are not installed there. The names here are distribution names, without extras.
"""
import os
import subprocess


LSP_DEPS = ['python-lsp-server', 'python-lsp-isort', 'pylsp-mypy', 'pylsp-rope', 'black', 'python-lsp-black',
            'isort', 'pyls-memestra', 'ptpython', 'ipython', 'pytest', 'build', 'pdoc', 'poetry']

_CHECK = ('import importlib.metadata as m, sys\nmissing = []\nfor n in sys.argv[1:]:\n'
          '    try: m.version(n)\n    except m.PackageNotFoundError: missing.append(n)\n'
          'print(" ".join(missing))\n')


def missing(venv) -> list:
    py = os.path.join(venv, 'bin', 'python')
    if not os.access(py, os.X_OK):
        return list(LSP_DEPS)
    r = subprocess.run([py, '-I', '-c', _CHECK] + LSP_DEPS, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('refused: the package check could not run in %s: %s' % (venv, r.stderr.strip()))
    return r.stdout.split()


