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
import select
import shutil
import signal
import subprocess
import tarfile
import tempfile
import threading
import time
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
    for pin in p.get('downloaded_plugins', []) + p.get('downloaded_metadata', []):
        dest = cache / pin['file']
        dest.parent.mkdir(parents=True, exist_ok=True)
        if not dest.exists():
            print('downloading %s' % dest.name, flush=True)
            download(pin['url'], dest)
        pins.check(pin, dest)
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


def _session(pid: int):
    """The session of a running process, or None."""
    try:
        with open('/proc/%d/stat' % pid) as f:
            data = f.read()
        return int(data[data.rindex(')') + 2:].split()[3])
    except (OSError, ValueError, IndexError):
        return None


def _in_session(sid: int, leader_gone: bool):
    """A pidfd for each process now in session sid, or None when sid's number belongs to another process.

    A pidfd names one process, whatever number is given out again later, so a signal sent through it reaches no
    other. Each process's session is read after its pidfd is held, and the process is kept only if it still lives
    then: so the number was its own throughout, and what was read was its own session. Linux gives out no number
    while a session of that number has a member; so once the leader is gone, a process that holds the number
    itself means the session had emptied and the number went to another process, whose session is not ours."""
    held = []
    for d in os.listdir('/proc'):
        if not d.isdigit():
            continue
        try:
            fd = os.pidfd_open(int(d))
        except OSError:
            continue
        try:
            if _session(int(d)) == sid:
                signal.pidfd_send_signal(fd, 0)
                held.append(fd)
                continue
        except OSError:
            pass
        os.close(fd)
    if leader_gone and os.path.exists('/proc/%d' % sid):
        for fd in held:
            os.close(fd)
        return None
    return held


def _stop(fds) -> None:
    """TERM each process, and KILL any still there two seconds later."""
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for fd in fds:
            try:
                signal.pidfd_send_signal(fd, sig)
            except OSError:
                pass
        end = time.monotonic() + 2
        waiting = list(fds)
        while waiting and sig == signal.SIGTERM and time.monotonic() < end:
            done, _, _ = select.select(waiting, [], [], max(0.0, end - time.monotonic()))
            waiting = [fd for fd in waiting if fd not in done]
        if not waiting:
            return


class Stopped(SystemExit):
    """A TERM or HUP reached this process while run_alone waited: it ends the build with 128 + the signal's number,
    as the signal itself would have, but only after run_alone has stopped what it started."""

    def __init__(self, signum: int):
        super().__init__(128 + signum)
        self.signum = signum


class _Signals:
    """Ctrl-C, TERM and HUP while run_alone runs. The first one ends the wait (KeyboardInterrupt, or Stopped), and
    from that moment any further one is held, so that none can cut the stop short; a signal that arrives while the
    clean-up after a normal end runs is held too, and acted on once it is done. A signal the build inherited as
    ignored (HUP under nohup, say) stays ignored. Only the main thread may set handlers; elsewhere nothing changes."""

    SIGNUMS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

    def __init__(self):
        self.old = {}
        self.held = []

    def __enter__(self):
        if threading.current_thread() is threading.main_thread():
            for s in self.SIGNUMS:
                h = signal.getsignal(s)
                if h is not signal.SIG_IGN and h is not None:   # None: a handler not set from Python; left alone
                    self.old[s] = signal.signal(s, self._first)
        return self

    def __exit__(self, *exc):
        for s, h in self.old.items():
            signal.signal(s, h)
        return False

    def _first(self, signum, frame):
        self.hold()   # before raising: a second one microseconds later is held, not raised over this one
        raise KeyboardInterrupt if signum == signal.SIGINT else Stopped(signum)

    def _keep(self, signum, frame):
        self.held.append(signum)

    def hold(self):
        for s in self.old:
            signal.signal(s, self._keep)

    def release(self):
        """Back to ending on the first one; one held meanwhile is acted on now."""
        for s in self.old:
            signal.signal(s, self._first)
        if self.held:
            s = self.held[0]
            self.held.clear()
            self.hold()
            raise KeyboardInterrupt if s == signal.SIGINT else Stopped(s)


def _stop_session(p, leader_gone: bool):
    """Stop everything now in p's session, and when p itself was still there, wait (at most ten seconds) for it to
    end. Returns how many processes were stopped, or None when the session could not be checked."""
    fds = _in_session(p.pid, leader_gone)
    if fds is None:
        return None
    try:
        _stop(fds)
    finally:
        for fd in fds:
            os.close(fd)
    if not leader_gone:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            print('warning: %s (process %d) had not ended ten seconds after it was killed' % (p.args[0], p.pid),
                  flush=True)
    return len(fds)


def run_alone(cmd, **kw):
    """Run cmd as the leader of a session of its own, and when it ends, stop whatever it left running there (a
    plugin test's helper process, say, which would otherwise run on for ever). Returns (completed, how many were
    stopped).

    A signal meant to end the build reaches this process alone, as cmd has a session of its own: Ctrl-C, and a
    TERM or HUP sent to the build's process group (by timeout, by kill, or by the terminal as it closes). On any of
    them it stops cmd and everything in its session, then goes on with it: KeyboardInterrupt for Ctrl-C, Stopped
    (a SystemExit with 128 + the signal's number) for TERM and HUP. Any further one during that stop is held and
    dropped, as the build is ending anyway; one that arrives while cmd starts, or during the clean-up after a normal
    end, is held and acted on once cmd is known, or once that clean-up is done. A signal inherited as ignored stays
    ignored (see _Signals)."""
    with _Signals() as signals:
        p = None
        try:
            signals.hold()   # while cmd starts: one that comes then is acted on once p is known
            p = subprocess.Popen(cmd, start_new_session=True, **kw)
            signals.release()
            rc = p.wait()
            signals.hold()   # inside the try: one handled as the handlers change still reaches the stop below
        except BaseException:
            signals.hold()
            if p is not None:
                # once p.wait() has reaped cmd, its number may be given out again: checked as such
                _stop_session(p, leader_gone=p.returncode is not None)
            raise
        stopped = _stop_session(p, leader_gone=True)
        signals.release()
    if stopped is None:
        print('warning: could not check what %s left running' % cmd[0], flush=True)
        stopped = 0
    return subprocess.CompletedProcess(cmd, rc), stopped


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
        # a home and a temporary folder of its own, both removed after it, so that the thousands of files the
        # plugins' tests leave in their temporary folder go with it. The temporary folder lies in /tmp, as Java's
        # own does: some tests need it outside any Git repository (the build folder may lie inside one) and at a
        # path without links. The home never lies inside it: some tests check that their files are not in
        # java.io.tmpdir
        with tempfile.TemporaryDirectory(prefix='home-', dir=str(outdir)) as home, \
                tempfile.TemporaryDirectory(prefix='netpy-build-', dir='/tmp', ignore_cleanup_errors=True) as tmp:
            env = {'HOME': home, 'TMPDIR': tmp, 'JAVA_HOME': str(jdk), 'PATH': '%s:/usr/bin:/bin' % (jdk / 'bin'),
                   'JAVA_TOOL_OPTIONS': '-Duser.home=%s -Djava.io.tmpdir=%s' % (home, tmp),
                   'LANG': os.environ.get('LANG', 'C.UTF-8'), 'DISPLAY': display, 'MAVEN_SKIP_RC': '1'}
            with open(log, 'w') as f:
                r, stopped = run_alone([str(mvn), '-B', '-ntp', '-Dmaven.repo.local=%s' % (cache / 'm2')] + args,
                                       cwd=src, env=env, stdout=f, stderr=subprocess.STDOUT)
            if stopped:
                print('  stopped %d process(es) the build of %s left running' % (stopped, plug['name']), flush=True)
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
