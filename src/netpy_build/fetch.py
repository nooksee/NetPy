"""Fetch the pinned inputs, set up the build tools, build the plugins from their pinned commits.

Every download is checked against pins.json; nb-javac also against Apache's signature by the pinned key
fingerprint when gpg is present. The build JDK and Maven are unpacked into folders named after their pins, so
a change of pin can never reuse an old unpack. Every plugin checkout must come from the pinned repository, be
exactly the pinned commit, lie on the pinned branch of its fork, and hold no file that is not in that commit
(git clean -ffdx removes ignored files too). Builds run with a scratch home, Maven's repository in the cache,
and the given display. NETPY_SKIP_TESTS=1 builds without the plugins' tests; BUILD.txt then says so.
"""
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from . import pins


def download(url: str, dest: Path) -> None:
    part = dest.with_name(dest.name + '.part')
    req = urllib.request.Request(url, headers={'User-Agent': 'netpy-build'})
    with urllib.request.urlopen(req) as r, open(part, 'wb') as f:
        shutil.copyfileobj(r, f, 1 << 20)
    part.rename(dest)


def fetch(cache: Path) -> None:
    p = pins.load()
    cache.mkdir(parents=True, exist_ok=True)
    for key in ('netbeans', 'jdk', 'nbjavac'):
        dest = cache / p[key]['file']
        if not dest.exists():
            print('downloading %s' % dest.name, flush=True)
            download(p[key]['url'], dest)
        pins.check(p[key], dest)
        print('ok %s' % dest.name)
    sig = p['nbjavac']['signature']
    if not shutil.which('gpg'):
        print('note: gpg not found; nb-javac checked by digest only')
        return
    asc, keys = cache / (p['nbjavac']['file'] + '.asc'), cache / 'netbeans-KEYS'
    if not asc.exists():
        download(sig['url'], asc)
    if not keys.exists():
        download(sig['keys'], keys)
    with tempfile.TemporaryDirectory() as g:
        os.chmod(g, 0o700)
        env = dict(os.environ, GNUPGHOME=g)
        subprocess.run(['gpg', '--batch', '--quiet', '--import', str(keys)], env=env, check=True, capture_output=True)
        r = subprocess.run(['gpg', '--batch', '--status-fd', '1', '--verify', str(asc), str(cache / p['nbjavac']['file'])],
                           env=env, capture_output=True, text=True)
    good = [l for l in r.stdout.splitlines() if l.startswith('[GNUPG:] VALIDSIG ')]
    if r.returncode != 0 or not good or good[0].split()[2] != sig['fingerprint']:
        raise SystemExit('refused: the nb-javac signature does not check out against key ' + sig['fingerprint'])
    print('ok nb-javac signature, key %s' % sig['fingerprint'])


def jdk_dir(cache: Path) -> Path:
    return cache / ('jdk-' + pins.load()['jdk']['sha256'][:16])


def maven_dir(cache: Path) -> Path:
    return cache / ('maven-' + pins.load()['netbeans']['sha512'][:16])


def toolchain(cache: Path) -> None:
    """Unpack the pinned JDK, and the Maven inside the pinned NetBeans archive, each checked against its pin first."""
    p = pins.load()
    jdk, mvn = jdk_dir(cache), maven_dir(cache)
    for unpack in (cache / 'jdk-unpack', cache / 'maven-unpack'):
        shutil.rmtree(unpack, ignore_errors=True)
    if not jdk.exists():
        pins.check(p['jdk'], cache / p['jdk']['file'])
        unpack = cache / 'jdk-unpack'
        with tarfile.open(cache / p['jdk']['file']) as t:
            for m in t.getmembers():
                if not (m.name + '/').startswith(p['jdk']['dir'] + '/'):
                    raise SystemExit('refused: unexpected entry in the JDK archive: ' + m.name)
            t.extractall(unpack, filter='tar')
        (unpack / p['jdk']['dir']).rename(jdk)
        unpack.rmdir()
    if not mvn.exists():
        pins.check(p['netbeans'], cache / p['netbeans']['file'])
        unpack = cache / 'maven-unpack'
        subprocess.run(['unzip', '-q', str(cache / p['netbeans']['file']), 'netbeans/java/maven/*', '-d', str(unpack)], check=True)
        (unpack / 'netbeans' / 'java' / 'maven').rename(mvn)
        shutil.rmtree(unpack)
    v = subprocess.run([str(jdk / 'bin' / 'java'), '-version'], capture_output=True, text=True).stderr.splitlines()[0]
    print('jdk: %s (%s); maven: %s' % (v, jdk.name, mvn.name))


def git(*args, cwd=None) -> str:
    r = subprocess.run(['git'] + list(args), cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('refused: git %s failed: %s' % (' '.join(args), (r.stderr or r.stdout).strip()))
    return r.stdout.strip()


TESTS_LINE = re.compile(r'^\[(?:INFO|WARNING|ERROR)\] (Tests run: (\d+), Failures: (\d+), Errors: (\d+), Skipped: (\d+).*)$')


def test_summary(log_text: str):
    """The test summary Maven's surefire prints after "Results:" (the last such summary in the log), as
    (line, run, failures, errors), or None when the log has none. Per-class lines (" -- in ...") are not summaries."""
    found, after_results = None, False
    for raw in log_text.splitlines():
        line = raw.strip()
        if line.endswith('Results:'):
            after_results = True
            continue
        m = TESTS_LINE.match(line)
        if m and after_results and ' -- in ' not in line:
            found = (m.group(1), int(m.group(2)), int(m.group(3)), int(m.group(4)))
            after_results = False
    return found


def build_plugins(cache: Path, outdir: Path, display: str) -> list:
    """Build each plugin from its pinned commit. A plugin's .nbm and its build record (<nbm>.json) reach outdir
    only after every check has passed: the build, and (unless NETPY_SKIP_TESTS=1) a test summary with tests run
    and no failure or error. Each build has a fresh home of its own; only Maven's repository (cache/m2) is shared,
    and MAVEN_SKIP_RC keeps any mavenrc of the build machine out."""
    p = pins.load()
    outdir.mkdir(parents=True, exist_ok=True)
    jdk, mvn = jdk_dir(cache), maven_dir(cache) / 'bin' / 'mvn'
    skip_tests = os.environ.get('NETPY_SKIP_TESTS') == '1'
    built = []
    for plug in p['plugins']:
        src = cache / 'src' / plug['name']
        if src.exists() and git('remote', 'get-url', 'origin', cwd=src) != plug['repo']:
            shutil.rmtree(src)
        if not src.exists():
            git('clone', '--quiet', plug['repo'], str(src))
        else:
            git('fetch', '--quiet', 'origin', cwd=src)
        git('checkout', '--quiet', '--force', '--detach', plug['commit'], cwd=src)
        git('clean', '--quiet', '-ffdx', cwd=src)
        if git('rev-parse', 'HEAD', cwd=src) != plug['commit']:
            raise SystemExit('refused: %s is not at its pinned commit' % plug['name'])
        if subprocess.run(['git', 'merge-base', '--is-ancestor', plug['commit'], 'origin/' + plug['branch']], cwd=src).returncode:
            raise SystemExit('refused: the pinned commit of %s is not on its branch %s' % (plug['name'], plug['branch']))
        if git('status', '--porcelain', '--ignored', cwd=src):
            raise SystemExit('refused: %s has files that are not in its pinned commit' % plug['name'])
        args = list(plug['maven']) + (['-DskipTests'] if skip_tests else [])
        log = outdir / (plug['name'] + '.build.log')
        print('building %s at %s ...' % (plug['name'], plug['commit'][:12]), flush=True)
        # never under /tmp: some plugin tests check that their files are not in java.io.tmpdir
        with tempfile.TemporaryDirectory(prefix='home-', dir=str(outdir)) as home:
            env = {'HOME': home, 'JAVA_HOME': str(jdk), 'PATH': '%s:/usr/bin:/bin' % (jdk / 'bin'),
                   'JAVA_TOOL_OPTIONS': '-Duser.home=%s' % home, 'LANG': os.environ.get('LANG', 'C.UTF-8'),
                   'DISPLAY': display, 'MAVEN_SKIP_RC': '1'}
            with open(log, 'w') as f:
                r = subprocess.run([str(mvn), '-B', '-ntp', '-Dmaven.repo.local=%s' % (cache / 'm2')] + args,
                                   cwd=src, env=env, stdout=f, stderr=subprocess.STDOUT)
        if r.returncode:
            raise SystemExit('refused: %s did not build; see %s' % (plug['name'], log))
        if skip_tests:
            tests = 'skipped (NETPY_SKIP_TESTS=1)'
        else:
            summary = test_summary(log.read_text(errors='replace'))
            if summary is None or summary[1] == 0:
                raise SystemExit('refused: %s ran no tests; see %s' % (plug['name'], log))
            if summary[2] or summary[3]:
                raise SystemExit('refused: %s has failing tests (%s); see %s' % (plug['name'], summary[0], log))
            tests = summary[0]
        nbm = src / plug['nbm']
        if not nbm.is_file():
            raise SystemExit('refused: %s built no %s' % (plug['name'], plug['nbm']))
        shutil.copy2(nbm, outdir / nbm.name)
        meta = {'name': plug['name'], 'repo': plug['repo'], 'branch': plug['branch'], 'commit': plug['commit'],
                'nbm': nbm.name, 'sha256': pins.digest(outdir / nbm.name), 'tests': tests}
        (outdir / (nbm.name + '.json')).write_text(json.dumps(meta, indent=1) + '\n')
        built.append(outdir / nbm.name)
        print('  built %s; %s' % (nbm.name, tests))
    return built
