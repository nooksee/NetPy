"""Make the Python plugin's language server for the package from config/pylsp.lock, and check that the plugin takes it.

1. Download each wheel the lock names into PACKAGE/pythonlsp/wheels; pip checks every hash.
2. Make the server environment in the app tree (app/netpy/pythonlsp/.venv) from those wheels alone, offline,
   exactly as install.sh does: python3 -m venv --without-pip, then the locked pip wheel installs the rest with
   --no-index --require-hashes --no-deps.
3. Start the app once, hidden, with a throwaway home and user folder. The plugin must find the server ready and
   install nothing; it writes its helper files beside the server and the user's own files in the user folder
   (never in the app tree).
4. Keep the helper files and the lock in PACKAGE/pythonlsp, and take the server folder out of the app tree: an
   environment names its own path, so the installer makes it again where it installs.
Every pip run sees a throwaway home, no pip configuration and no user site (lock.pip_env).
"""
import shutil
import subprocess
from pathlib import Path

from . import lock, pins, pipdone, trial

SERVER_FILES = ('schema.json', 'nb_test_runner.py', 'toml_handler.py')
USER_FILES = ('settings.json', 'repos.json', 'platforms.json', 'envs.json')


def make_server(venv: Path, wheels: Path, lock_file: Path, home: Path) -> str:
    """The installer's offline path, run at build time. Returns the server's version line."""
    pip_whl = sorted(wheels.glob('pip-*.whl'))
    if len(pip_whl) != 1:
        raise SystemExit('refused: the lock must hold exactly one pip wheel; found %d' % len(pip_whl))
    env = lock.pip_env(home)
    subprocess.run(['python3', '-m', 'venv', '--without-pip', str(venv)], env=env, check=True)
    py = str(venv / 'bin' / 'python')
    subprocess.run([py, str(pip_whl[0] / 'pip'), '--isolated', 'install', '--no-cache-dir', '--quiet', '--no-index',
                    '--find-links', str(wheels), '--require-hashes', '--no-deps', '-r', str(lock_file)], env=env, check=True)
    r = subprocess.run([py, '-I', '-m', 'pylsp', '--version'], env=env, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('FAIL: the server made from the lock does not start: ' + r.stderr.strip())
    return (r.stdout + r.stderr).strip()


def prime(pkg: Path, linger: int = 60) -> None:
    app = pkg / 'app'
    lsp = app / 'netpy' / 'pythonlsp'
    venv = lsp / '.venv'
    if '-J-Dnetbeans.python.lsp.dir=\\"${BASEDIR}/netpy/pythonlsp\\"' not in (app / 'etc' / 'netbeans.conf').read_text():
        raise SystemExit('refused: netbeans.conf does not name the server folder')
    keep = pkg / 'pythonlsp'
    if lsp.exists() or keep.exists():
        raise SystemExit('refused: %s or %s exists already' % (lsp, keep))
    work = pkg.parent / 'prime'
    shutil.rmtree(work, ignore_errors=True)
    home = work / 'pip-home'
    home.mkdir(parents=True)

    wheels = keep / 'wheels'
    lock.download(lock.tool_python(home), lock.LOCK, wheels, home)
    shutil.copy2(lock.LOCK, keep / 'pylsp.lock')
    lsp.mkdir(parents=True)
    version = make_server(venv, wheels, keep / 'pylsp.lock', home)
    miss = pipdone.missing(venv)
    if miss:
        raise SystemExit('FAIL: the lock lacks packages the plugin wants: ' + ' '.join(miss))

    s = trial.run(app, work / 'trial', linger=linger)
    fails = []
    if s['installed_python_server']:
        fails.append('the plugin installed the server again')
    if s['failed'] or s['severe']:
        fails.append('module failures %d, SEVERE lines %d' % (s['failed'], s['severe']))
    for f in SERVER_FILES:
        if not (lsp / f).is_file():
            fails.append('the plugin did not write %s beside the server' % f)
    for f in USER_FILES:
        if (lsp / f).exists():
            fails.append('the plugin wrote the user file %s into the app tree' % f)
        if not (work / 'trial' / 'userdir' / '.pythonlsp' / f).is_file():
            fails.append('the plugin did not write the user file %s into the user folder' % f)
    if fails:
        raise SystemExit('FAIL: ' + '; '.join(fails) + ' (log: %s)' % s['log'])
    for f in SERVER_FILES:
        shutil.copy2(lsp / f, keep / f)
    shutil.rmtree(lsp)
    trial.clean(work / 'trial')
    shutil.rmtree(home)
    line = 'python server: %s; %d packages from config/pylsp.lock sha256 %s' % (
        version, len(lock.read()), pins.digest(keep / 'pylsp.lock'))
    with open(app / 'netpy' / 'BUILD.txt', 'a') as f:
        f.write(line + '\n')
    print(line)
