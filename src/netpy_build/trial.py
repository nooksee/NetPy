"""Start a NetPy app tree once on a private invisible display, read its log, stop it.

The start gets a throwaway home, cache and user folder (unless a home or user folder is given), and Java's
user.home is set to that home too, so no plugin reaches the real home. args are passed to the launcher (a
folder opens as a project). The process group is ended whatever happens.
"""
import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

from . import xvfb


def summary(log: Path) -> dict:
    text = log.read_text(errors='replace')
    m = re.search(r'^  Product Version *= *(.*)$', text, re.M)
    on, inside = 0, False
    for line in text.splitlines():
        if 'Turning on modules:' in line:
            inside, on = True, 0
            continue
        if inside:
            if line.startswith('\t'):
                on += 1
            else:
                inside = False
    return {'product': m.group(1).strip() if m else '', 'on': on,
            'failed': text.count('could not install some modules'),
            'severe': len(re.findall(r'^SEVERE', text, re.M)),
            'installed_python_server': bool(re.search(r'PythonUtility\]: \[.*-m, (venv|pip)', text)),
            'modules': set(re.findall(r'^\t([A-Za-z0-9_.]+)(?:/\d+)? \[', text, re.M)),
            'log': log}


def run(app: Path, out: Path, wait: int = 180, linger: int = 25, until=None, userdir: Path = None,
        home: Path = None, args=()) -> dict:
    if out.exists():
        raise SystemExit('refused: %s exists' % out)
    home, cache = home or out / 'home', out / 'cache'
    ud = userdir or out / 'userdir'
    for d in (home, cache, ud):
        d.mkdir(parents=True, exist_ok=True)
    log = ud / 'var' / 'log' / 'messages.log'
    with xvfb.display(97) as disp:
        env = {'HOME': str(home), 'USER': os.environ.get('USER', 'netpy'), 'LOGNAME': os.environ.get('LOGNAME', 'netpy'),
               'LANG': os.environ.get('LANG', 'C.UTF-8'), 'PATH': '/usr/bin:/bin', 'DISPLAY': disp}
        with open(out / 'launcher.log', 'wb') as lf:
            proc = subprocess.Popen([str(app / 'bin' / 'netbeans'), '--nosplash', '--userdir', str(ud), '--cachedir',
                                     str(cache), '-J-Duser.home=%s' % home] + [str(a) for a in args],
                                    env=env, cwd=str(out), stdout=lf, stderr=subprocess.STDOUT,
                                    start_new_session=True)
            try:
                deadline = time.time() + wait
                while time.time() < deadline:
                    text = log.read_text(errors='replace') if log.exists() else ''
                    if 'could not install some modules' in text:
                        time.sleep(3)
                        break
                    if 'Turning on modules' in text:
                        end = time.time() + linger
                        while time.time() < end:
                            if until is not None and until():
                                break
                            time.sleep(5)
                        break
                    time.sleep(1)
            finally:
                for sig, pause in ((signal.SIGTERM, 2), (signal.SIGKILL, 0)):
                    try:
                        os.killpg(proc.pid, sig)
                    except ProcessLookupError:
                        break
                    time.sleep(pause)
                proc.wait()
    if not log.exists():
        raise SystemExit('no messages.log was written by the trial start in %s' % out)
    shutil.copy2(log, out / 'messages.log')
    s = summary(out / 'messages.log')
    print('trial: product "%s"; modules on %d; failure warning %d; severe %d'
          % (s['product'], s['on'], s['failed'], s['severe']), flush=True)
    return s


def clean(out: Path) -> None:
    for d in ('home', 'userdir', 'cache'):
        shutil.rmtree(out / d, ignore_errors=True)
