"""Install a package tree into a throwaway home, the way a user would, and check what a user must get.

1. install.sh into the throwaway home: the Python server is made offline, and every file the install promises
   is there (the launcher entry carries NetPy's marker; uninstall.sh and TOP-LEVEL.txt are inside the install);
2. install.sh again without --replace refuses; with --replace it moves the first install aside and carries the
   Python plugin's settings forward from it;
3. a hidden start of the installed NetPy, with the user folder the installer seeded and a small Maven project
   given on the command line: it calls itself NetPy <version>; no module fails; no SEVERE line; the Python
   plugin installs nothing; the modules in MUST_BE_ON are on; the Maven project opens as a Maven project; the
   Python plugin's user files are in the user folder and none in the install; nothing is written under
   ~/.netbeans;
4. uninstall.sh from inside the install removes it, its command and its launcher entry, lists the install moved
   aside, and keeps ~/.netpy.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import urllib.parse
from pathlib import Path

from . import trial

MUST_BE_ON = ('io.github.albilu.python', 'io.github.moacirrf.netbeans.markdown',
              'kiwi.ingenuity.aicoder.AiCoderNetbeansPlugin', 'org.netbeans.libs.nbjavacapi', 'org.netbeans.modules.projectui',
              'org.netbeans.modules.maven', 'org.netbeans.modules.maven.grammar', 'org.netbeans.modules.java.editor',
              'org.netbeans.modules.debugger.jpda.ui')

USER_FILES = ('settings.json', 'repos.json', 'platforms.json', 'envs.json')

POM = '''<?xml version="1.0" encoding="UTF-8"?>
<project xmlns="http://maven.apache.org/POM/4.0.0">
  <modelVersion>4.0.0</modelVersion>
  <groupId>netpy.test</groupId>
  <artifactId>maven-demo</artifactId>
  <version>1.0</version>
  <name>NetPy Maven Demo</name>
  <packaging>jar</packaging>
  <properties><maven.compiler.release>21</maven.compiler.release></properties>
</project>
'''


def _install(pkg: Path, env: dict, log: Path, *args) -> subprocess.CompletedProcess:
    r = subprocess.run(['bash', str(pkg / 'install.sh')] + list(args), env=env, capture_output=True, text=True)
    log.write_text(r.stdout + r.stderr)
    return r


def test_install(pkg: Path, extra_modules=()) -> None:
    t = pkg.parent / 'testinstall'
    shutil.rmtree(t, ignore_errors=True)
    home = t / 'home'
    home.mkdir(parents=True)
    version = (pkg / 'VERSION').read_text().strip()
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'LANG': os.environ.get('LANG', 'C.UTF-8')}
    fails = []

    # 1. a first install
    r = _install(pkg, env, t / 'install-1.log')
    print(r.stdout, end='')
    if r.returncode or 'Python language server ready' not in r.stdout:
        raise SystemExit('FAIL: the installer did not finish, or did not make the Python server offline; see %s' % (t / 'install-1.log'))
    app = home / '.local' / 'share' / 'netpy'
    desktop = home / '.local' / 'share' / 'applications' / 'netpy.desktop'
    for need in (app / 'bin' / 'netbeans', home / '.local' / 'bin' / 'netpy', desktop, home / '.netpy' / '32' / 'config' / 'Toolbars',
                 app / 'netpy' / 'uninstall.sh', app / 'netpy' / 'nbrunning.py', app / 'netpy' / 'nbguard.py', app / 'netpy' / 'TOP-LEVEL.txt',
                 app / 'netpy' / 'pythonlsp' / '.venv' / 'bin' / 'python', app / 'netpy' / 'licenses', app / 'netpy' / 'THIRD-PARTY.txt'):
        if not (need.exists() or need.is_symlink()):
            raise SystemExit('FAIL: the install is incomplete: no %s' % need)
    d = desktop.read_text()
    if 'X-NetPy=true' not in d or 'Exec="%s/bin/netbeans" %%F' % app not in d:
        fails.append('the launcher entry lacks its marker or its quoted Exec line')

    # 2. again: without --replace it refuses; with it, the first install moves aside and its Python settings come along
    r = _install(pkg, env, t / 'install-2.log')
    if r.returncode != 2 or '--replace' not in r.stdout:
        fails.append('a second install without --replace did not refuse')
    marker = '{"netpy-test": "carried"}\n'
    (app / 'netpy' / 'pythonlsp' / 'platforms.json').write_text(marker)   # the layout before NetPy 32.2.0
    r = _install(pkg, env, t / 'install-3.log', '--replace')
    print(r.stdout, end='')
    olds = sorted(app.parent.glob('netpy.old-*'))
    if r.returncode or len(olds) != 1:
        raise SystemExit('FAIL: install --replace did not move the first install aside; see %s' % (t / 'install-3.log'))
    carried = home / '.netpy' / '32' / '.pythonlsp' / 'platforms.json'
    if not carried.is_file() or carried.read_text() != marker:
        fails.append('install --replace did not carry the Python plugin\'s settings forward')
    else:
        carried.unlink()   # the start below must see the plugin write its own

    # 3. a hidden start, opening a small Maven project
    proj = t / 'maven-demo'
    (proj / 'src' / 'main' / 'java' / 'demo').mkdir(parents=True)
    (proj / 'pom.xml').write_text(POM)
    (proj / 'src' / 'main' / 'java' / 'demo' / 'App.java').write_text(
        'package demo;\n\npublic class App {\n    public static void main(String[] args) {\n        System.out.println("NetPy");\n    }\n}\n')
    userdir = home / '.netpy' / '32'
    s = trial.run(app, t / 'trial', linger=45, userdir=userdir, home=home, args=[proj])
    if s['product'] != 'NetPy %s' % version:
        fails.append('the product calls itself "%s"' % s['product'])
    if s['failed']:
        fails.append('a module failed')
    if s['severe']:
        fails.append('%d SEVERE lines' % s['severe'])
    if s['installed_python_server']:
        fails.append('the start installed the Python server again')
    for m in tuple(MUST_BE_ON) + tuple(extra_modules):
        if m not in s['modules']:
            fails.append('%s is not on' % m)
    for f in USER_FILES:
        if (app / 'netpy' / 'pythonlsp' / f).exists():
            fails.append('the Python plugin wrote %s into the install' % f)
        if not (userdir / '.pythonlsp' / f).is_file():
            fails.append('the Python plugin did not write %s into the user folder' % f)
    for stray in ('.netbeans', '.openjfx'):
        if (home / stray).exists():
            fails.append('something wrote ~/%s: %s' % (stray, sorted(p.name for p in (home / stray).iterdir())))
    opened = maven_project_opened(userdir, proj, t / 'trial' / 'cache')
    if opened is not True:
        fails.append('the Maven project did not open as a Maven project (%s)' % opened)

    # 4. uninstall from inside the install
    r = subprocess.run(['bash', str(app / 'netpy' / 'uninstall.sh')], env=env, capture_output=True, text=True)
    (t / 'uninstall.log').write_text(r.stdout + r.stderr)
    if r.returncode or app.exists() or (home / '.local' / 'bin' / 'netpy').is_symlink() or desktop.exists():
        fails.append('uninstall.sh left the install, its command or its launcher entry; see %s' % (t / 'uninstall.log'))
    if 'netpy.old-' not in r.stdout or not userdir.is_dir():
        fails.append('uninstall.sh did not list the install moved aside, or did not keep ~/.netpy')

    if fails:
        raise SystemExit('FAIL: ' + '; '.join(fails) + ' (log: %s)' % s['log'])
    trial.clean(t / 'trial')
    write_pass(pkg)
    print('install test passed: NetPy %s, %d modules on, a Maven project opened, install --replace and uninstall checked'
          % (version, s['on']))


def maven_project_opened(userdir: Path, proj: Path, cachedir: Path):
    """True when all hold: the IDE recorded the project as open (projectui's openProjectsURLs) under the display
    name Maven gives it (the pom's <name>, which differs from the folder name), and the Java indexer compiled the
    project's class demo/App from src/main/java, which it does only once a Java-capable project type has given it
    that folder as a source root. Otherwise what was seen."""
    prefs = userdir / 'config' / 'Preferences' / 'org' / 'netbeans' / 'modules' / 'projectui.properties'
    urls = [l.split('=', 1)[1].replace('\\:', ':') for l in (prefs.read_text(errors='replace').splitlines() if prefs.exists() else [])
            if l.startswith('openProjectsURLs.')]
    want = proj.resolve().as_posix().rstrip('/')
    lines = prefs.read_text(errors='replace').splitlines() if prefs.exists() else []
    names = {l.split('=', 1)[0].rsplit('.', 1)[1]: l.split('=', 1)[1] for l in lines if l.startswith('openProjectsDisplayNames.')}
    index = [l.split('=', 1)[0].rsplit('.', 1)[1] for l in lines if l.startswith('openProjectsURLs.')
             and urllib.parse.unquote(l.split('=', 1)[1].replace('\\:', ':'))[len('file:'):].strip('/') == want.strip('/')]
    recorded = bool(index)
    maven_named = recorded and names.get(index[0]) == 'NetPy Maven Demo'
    indexed = any(cachedir.glob('index/s*/java/*/classes/demo/App.sig'))
    if recorded and maven_named and indexed:
        return True
    return json.dumps({'recorded_open': recorded, 'open_urls': urls, 'display_names': names,
                       'maven_display_name': maven_named, 'java_indexed_demo_App': indexed})


PASS = 'TESTED.txt'


def tree_digest(pkg: Path) -> str:
    """One sha256 over every file of the package tree (path and bytes), but the pass record itself."""
    h = hashlib.sha256()
    for f in sorted(x for x in pkg.rglob('*') if (x.is_file() or x.is_symlink()) and x.name != PASS):
        h.update(f.relative_to(pkg).as_posix().encode() + b'\0')
        h.update(os.readlink(f).encode() if f.is_symlink() else f.read_bytes())
        h.update(b'\0')
    return h.hexdigest()


def write_pass(pkg: Path) -> None:
    """Record, outside the package, that this exact tree passed the install test; pack refuses without it."""
    (pkg.parent / PASS).write_text('%s %s\n' % (tree_digest(pkg), pkg.name))


def check_pass(pkg: Path) -> None:
    rec = pkg.parent / PASS
    want = '%s %s' % (tree_digest(pkg), pkg.name)
    if not rec.exists() or rec.read_text().strip() != want:
        raise SystemExit('refused: %s has not passed the install test as it is now; run netpy-build test first' % pkg.name)
