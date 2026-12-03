"""The build record and test-summary checks, the Maven project check and the third-party list."""
import json

import pytest

from netpy_build import assemble, fetch, pins, testinstall, thirdparty

SUREFIRE_OK = '''[INFO] Tests run: 6, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.03 s -- in a.FooTest
[INFO]
[INFO] Results:
[INFO]
[INFO] Tests run: 34, Failures: 0, Errors: 0, Skipped: 0
[INFO]
[INFO] BUILD SUCCESS
'''


def test_the_summary_is_the_line_after_results_not_a_class_line():
    assert fetch.test_summary(SUREFIRE_OK) == ('Tests run: 34, Failures: 0, Errors: 0, Skipped: 0', 34, 0, 0)


def test_a_summary_with_failures_or_flakes_is_read_as_such():
    log = '[INFO] Results:\n[ERROR] Failures:\n[ERROR]   a.FooTest.x:3\n[ERROR] Tests run: 9, Failures: 1, Errors: 0, Skipped: 0\n'
    assert fetch.test_summary(log)[2:] == (1, 0)
    flaky = '[INFO] Results:\n[WARNING] Tests run: 9, Failures: 0, Errors: 0, Skipped: 0, Flakes: 1\n'
    assert fetch.test_summary(flaky)[1] == 9


def test_no_results_section_is_no_summary():
    assert fetch.test_summary('[INFO] Tests run: 6, Failures: 0, Errors: 0, Skipped: 0 -- in a.FooTest\n') is None


@pytest.fixture
def pinned(tmp_path):
    cache = tmp_path / 'cache'
    cache.mkdir()
    javac = cache / 'nbjavac.nbm'
    javac.write_bytes(b'javac')
    plugdir = tmp_path / 'plugins'
    plugdir.mkdir()
    nbm = plugdir / 'p-1.nbm'
    nbm.write_bytes(b'plugin')
    p = {'nbjavac': {'file': 'nbjavac.nbm', 'sha256': pins.digest(javac)},
         'plugins': [{'name': 'P', 'repo': 'https://github.com/nooksee/P.git', 'commit': 'c' * 40, 'nbm': 'target/p-1.nbm'}]}
    rec = {'name': 'P', 'repo': p['plugins'][0]['repo'], 'commit': 'c' * 40, 'sha256': pins.digest(nbm), 'tests': 'Tests run: 1'}
    (plugdir / 'p-1.nbm.json').write_text(json.dumps(rec))
    return cache, p, [nbm, javac], rec


def test_records_are_accepted_when_they_match_the_pins_and_the_files(pinned):
    cache, p, plugins, rec = pinned
    out = assemble.plugin_records(cache, p, plugins)
    assert out[str(plugins[1])] is None and out[str(plugins[0])]['commit'] == 'c' * 40


def test_a_plugin_without_its_record_or_with_another_file_is_refused(pinned):
    cache, p, plugins, rec = pinned
    plugins[0].write_bytes(b'not the built plugin')
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins)
    (plugins[0].parent / 'p-1.nbm.json').unlink()
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins)


def test_a_record_for_another_commit_or_a_missing_plugin_is_refused(pinned):
    cache, p, plugins, rec = pinned
    rec['commit'] = 'd' * 40
    (plugins[0].parent / 'p-1.nbm.json').write_text(json.dumps(rec))
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins)
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins[1:])


def write_prefs(userdir, lines):
    d = userdir / 'config' / 'Preferences' / 'org' / 'netbeans' / 'modules'
    d.mkdir(parents=True)
    (d / 'projectui.properties').write_text('\n'.join(lines) + '\n')


def test_the_maven_check_reads_netbeans_own_spelling(tmp_path):
    proj, cache, userdir = tmp_path / 'maven demo', tmp_path / 'cache', tmp_path / 'u'
    proj.mkdir()
    (cache / 'index' / 's3' / 'java' / '16' / 'classes' / 'demo').mkdir(parents=True)
    (cache / 'index' / 's3' / 'java' / '16' / 'classes' / 'demo' / 'App.sig').write_bytes(b'')
    write_prefs(userdir, ['openProjectsDisplayNames.0=NetPy Maven Demo',
                          'openProjectsURLs.0=file:%s/' % str(proj).replace(' ', '%20')])
    assert testinstall.maven_project_opened(userdir, proj, cache) is True


def test_the_maven_check_refuses_a_project_open_under_its_folder_name(tmp_path):
    proj, cache, userdir = tmp_path / 'maven-demo', tmp_path / 'cache', tmp_path / 'u'
    proj.mkdir()
    write_prefs(userdir, ['openProjectsDisplayNames.0=maven-demo', 'openProjectsURLs.0=file:%s/' % proj])
    assert testinstall.maven_project_opened(userdir, proj, cache) is not True


def test_pack_needs_a_pass_for_the_tree_as_it_is(tmp_path):
    pkg = tmp_path / 'netpy-0'
    pkg.mkdir()
    (pkg / 'VERSION').write_text('0\n')
    with pytest.raises(SystemExit):
        testinstall.check_pass(pkg)
    testinstall.write_pass(pkg)
    testinstall.check_pass(pkg)
    (pkg / 'VERSION').write_text('1\n')
    with pytest.raises(SystemExit):
        testinstall.check_pass(pkg)


def test_a_bundled_jar_is_named_by_its_bytes_and_its_pom_licence(tmp_path):
    m2 = tmp_path / 'm2'
    art = m2 / 'org' / 'example' / 'lib' / '1.2'
    art.mkdir(parents=True)
    (art / 'lib-1.2.jar').write_bytes(b'jar bytes')
    (art / 'lib-1.2.pom').write_text('<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><groupId>org.example'
                                     '</groupId><artifactId>parent</artifactId><version>9</version></parent></project>')
    par = m2 / 'org' / 'example' / 'parent' / '9'
    par.mkdir(parents=True)
    (par / 'parent-9.pom').write_text('<project><licenses><license><name>MIT License</name></license></licenses></project>')
    cluster = tmp_path / 'netpy'
    (cluster / 'modules' / 'ext' / 'x').mkdir(parents=True)
    (cluster / 'modules' / 'ext' / 'x' / 'lib.jar').write_bytes(b'jar bytes')
    out = tmp_path / 'THIRD-PARTY.txt'
    assert thirdparty.write(cluster, m2, out) == 1
    assert 'org.example:lib:1.2; licence: MIT License' in out.read_text()


def test_run_alone_stops_what_the_command_left_running(tmp_path):
    import os
    import subprocess
    import time
    from netpy_build import fetch
    mark = tmp_path / 'pid'
    r, stopped = fetch.run_alone(['sh', '-c', 'sleep 300 & echo $! > "$1"; exit 3', 'sh', str(mark)])
    assert r.returncode == 3 and stopped == 1
    pid = int(mark.read_text())
    time.sleep(0.2)
    alive = os.path.exists('/proc/%d' % pid) and open('/proc/%d/stat' % pid).read().split(') ')[1][0] != 'Z'
    assert not alive


def test_run_alone_with_nothing_left(tmp_path):
    from netpy_build import fetch
    r, stopped = fetch.run_alone(['true'])
    assert r.returncode == 0 and stopped == 0


def _alive(pid):
    import os
    try:
        return open('/proc/%d/stat' % pid).read().rsplit(') ', 1)[1][0] != 'Z'
    except OSError:
        return False


def test_run_alone_interrupted_stops_the_command_and_what_it_started(tmp_path):
    import os
    import pathlib
    import signal
    import subprocess
    import sys
    import time
    src = str(pathlib.Path(__file__).resolve().parent.parent / 'src')
    mark = tmp_path / 'pids'
    code = ('import sys; sys.path.insert(0, %r); from netpy_build import fetch; '
            'fetch.run_alone(["sh", "-c", "sleep 300 & echo $$ $! > \\"$1\\"; sleep 300", "sh", %r])' % (src, str(mark)))
    py = subprocess.Popen([sys.executable, '-I', '-B', '-c', code], stderr=subprocess.DEVNULL)
    end = time.monotonic() + 15
    while not (mark.exists() and len(mark.read_text().split()) == 2) and time.monotonic() < end:
        time.sleep(0.05)
    pids = [int(n) for n in mark.read_text().split()]
    try:
        assert all(_alive(q) for q in pids)
        py.send_signal(signal.SIGINT)
        assert py.wait(timeout=15) != 0
        time.sleep(0.2)
        assert not any(_alive(q) for q in pids)
    finally:   # a failing run leaves nothing behind: the shell (pids[0]) leads the session
        for fd in fetch._in_session(pids[0], leader_gone=False) or []:
            signal.pidfd_send_signal(fd, signal.SIGKILL)
            os.close(fd)


def test_a_session_whose_number_another_process_holds_is_not_ours():
    import os
    import subprocess
    from netpy_build import fetch
    other = subprocess.Popen(['sleep', '30'], start_new_session=True)
    try:
        assert fetch._in_session(other.pid, leader_gone=True) is None
        fds = fetch._in_session(other.pid, leader_gone=False)
        assert len(fds) == 1
        for fd in fds:
            os.close(fd)
    finally:
        other.kill()
        other.wait()


def test_the_release_file_holds_root_and_nothing_others_may_write(tmp_path):
    import tarfile
    from netpy_build import cli
    pkg = tmp_path / 'netpy-0'
    (pkg / 'app').mkdir(parents=True)
    (pkg / 'app' / 'f').write_text('x')
    (pkg / 'app' / 'f').chmod(0o666)
    (pkg / 'app').chmod(0o777)
    (pkg / 'app' / 'l').symlink_to('f')
    out = tmp_path / 'netpy-0.tar.gz'
    cli.pack_tar(tmp_path, 'netpy-0', out)
    with tarfile.open(out) as t:
        members = t.getmembers()
    assert {(m.uid, m.gid, m.uname, m.gname) for m in members} == {(0, 0, '', '')}
    assert all(m.mode & 0o022 == 0 for m in members if not m.issym())
    assert {m.name: m.mode for m in members}['netpy-0/app/f'] == 0o644


def _run_alone_in_a_child(tmp_path, script):
    """A Python process of its own session that runs fetch.run_alone(['sh', '-c', script, 'sh', MARK]) and the pids
    the script writes into MARK (the shell's first): returns (the Python process, the pids)."""
    import pathlib
    import subprocess
    import sys
    import time
    src = str(pathlib.Path(__file__).resolve().parent.parent / 'src')
    mark = tmp_path / 'pids'
    code = ('import sys; sys.path.insert(0, %r); from netpy_build import fetch; '
            'fetch.run_alone(["sh", "-c", %r, "sh", %r])' % (src, script, str(mark)))
    py = subprocess.Popen([sys.executable, '-I', '-B', '-c', code], stderr=subprocess.DEVNULL, start_new_session=True)
    end = time.monotonic() + 15
    while not (mark.exists() and len(mark.read_text().split()) == 2) and time.monotonic() < end:
        time.sleep(0.05)
    return py, [int(n) for n in mark.read_text().split()]


def _kill_session(leader):
    import os
    import signal
    from netpy_build import fetch
    for fd in fetch._in_session(leader, leader_gone=False) or []:
        signal.pidfd_send_signal(fd, signal.SIGKILL)
        os.close(fd)


def test_run_alone_ended_by_term_or_hup_on_the_group_stops_the_command_first(tmp_path):
    """timeout, kill, or a terminal that closes, sends TERM or HUP to the build's process group; the command,
    in a session of its own, does not get it, so run_alone stops it before the build ends with 128 + signal."""
    import os
    import signal
    import time
    for sig in (signal.SIGTERM, signal.SIGHUP):
        (tmp_path / 'pids').unlink(missing_ok=True)
        py, pids = _run_alone_in_a_child(tmp_path, 'sleep 300 & echo $$ $! > "$1"; sleep 300')
        try:
            assert all(_alive(q) for q in pids)
            os.killpg(py.pid, sig)
            assert py.wait(timeout=15) == 128 + sig
            time.sleep(0.2)
            assert not any(_alive(q) for q in pids)
        finally:
            _kill_session(pids[0])
            if py.poll() is None:
                py.kill()


def test_a_second_ctrl_c_does_not_cut_the_stop_short(tmp_path):
    """The command and its helper ignore TERM: only the KILL two seconds later stops them, and a second Ctrl-C
    half a second into the stop must not skip it."""
    import signal
    import time
    py, pids = _run_alone_in_a_child(tmp_path, 'trap "" TERM; sleep 300 & echo $$ $! > "$1"; while :; do sleep 1; done')
    try:
        assert all(_alive(q) for q in pids)
        py.send_signal(signal.SIGINT)
        time.sleep(0.5)
        py.send_signal(signal.SIGINT)
        assert py.wait(timeout=20) != 0
        time.sleep(0.2)
        assert not any(_alive(q) for q in pids)
    finally:
        _kill_session(pids[0])
        if py.poll() is None:
            py.kill()


def test_a_hup_the_build_inherited_as_ignored_stays_ignored(tmp_path):
    """Under nohup the build ignores HUP; run_alone must not undo that, so a closing terminal ends nothing."""
    import os
    import pathlib
    import signal
    import subprocess
    import sys
    import time
    src = str(pathlib.Path(__file__).resolve().parent.parent / 'src')
    mark = tmp_path / 'pids'
    code = ('import signal, sys; sys.path.insert(0, %r); from netpy_build import fetch; '
            'r, n = fetch.run_alone(["sh", "-c", "sleep 300 & echo $$ $! > \\"$1\\"; sleep 2; exit 7", "sh", %r]); '
            'print(r.returncode, n)' % (src, str(mark)))
    py = subprocess.Popen([sys.executable, '-I', '-B', '-c', code], stdout=subprocess.PIPE, text=True,
                          start_new_session=True, preexec_fn=lambda: signal.signal(signal.SIGHUP, signal.SIG_IGN))
    end = time.monotonic() + 15
    while not (mark.exists() and len(mark.read_text().split()) == 2) and time.monotonic() < end:
        time.sleep(0.05)
    pids = [int(n) for n in mark.read_text().split()]
    try:
        os.killpg(py.pid, signal.SIGHUP)
        out, _ = py.communicate(timeout=20)
        assert py.returncode == 0 and out.split() == ['7', '1'], (py.returncode, out)
        assert not any(_alive(q) for q in pids)
    finally:
        _kill_session(pids[0])
        if py.poll() is None:
            py.kill()


def test_a_signal_during_the_clean_up_after_a_normal_end_is_acted_on_after_it(tmp_path):
    """The command ends at once and leaves a helper that ignores TERM, so the clean-up takes its two seconds before
    KILL; a Ctrl-C half a second into it is held, not lost: the build ends once the helper is stopped."""
    import signal
    import time
    py, pids = _run_alone_in_a_child(tmp_path, 'trap "" TERM; sleep 300 & echo $$ $! > "$1"; exit 0')
    try:
        time.sleep(0.5)
        assert _alive(pids[1])
        py.send_signal(signal.SIGINT)
        assert py.wait(timeout=20) != 0
        assert not _alive(pids[1])
    finally:
        _kill_session(pids[0])
        if py.poll() is None:
            py.kill()


def test_a_second_signal_right_after_the_first_is_held_not_raised_over_it():
    """A closing terminal sends HUP twice, microseconds apart: the second must not raise a new Stopped inside the
    handling of the first, or the stop is skipped."""
    import os
    import signal
    import time
    import pytest
    from netpy_build import fetch
    with fetch._Signals() as sig:
        if signal.SIGHUP not in sig.old:
            pytest.skip('HUP is ignored in this test run')
        with pytest.raises(fetch.Stopped) as first:
            os.kill(os.getpid(), signal.SIGHUP)
            time.sleep(5)
        os.kill(os.getpid(), signal.SIGHUP)
        time.sleep(0.2)
        assert first.value.code == 128 + signal.SIGHUP and sig.held == [signal.SIGHUP]
        with pytest.raises(fetch.Stopped):
            sig.release()
    assert signal.getsignal(signal.SIGHUP) is not sig._keep


def test_a_signal_while_the_command_starts_still_stops_it(tmp_path):
    """A TERM that comes while Popen starts the command (here sent from inside Popen, after the fork) is held until
    the command is known, then acted on: the command is stopped before the build ends with 143."""
    import pathlib
    import subprocess
    import sys
    import time
    src = str(pathlib.Path(__file__).resolve().parent.parent / 'src')
    mark = tmp_path / 'pid'
    code = r"""
import os, signal, subprocess, sys
sys.path.insert(0, %r)
from netpy_build import fetch
Real = subprocess.Popen
class Starting(Real):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        open(%r, 'w').write(str(self.pid))
        os.kill(os.getpid(), signal.SIGTERM)
subprocess.Popen = Starting
fetch.run_alone(['sleep', '300'])
""" % (src, str(mark))
    py = subprocess.Popen([sys.executable, '-I', '-B', '-c', code], stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        assert py.wait(timeout=20) == 143
        pid = int(mark.read_text())
        time.sleep(0.2)
        assert not _alive(pid)
    finally:
        if mark.exists():
            _kill_session(int(mark.read_text()))
        if py.poll() is None:
            py.kill()


def test_every_python_these_tests_start_runs_with_minus_B():
    # each child these tests start imports this tree's own files (src/netpy_build); without -B it would leave a cache
    # file beside them
    import ast
    lists = [n for n in ast.walk(ast.parse(open(__file__).read()))
             if isinstance(n, ast.List) and n.elts and ast.unparse(n.elts[0]) == 'sys.executable']
    assert len(lists) >= 4, 'no python started here was found, so this guards nothing'
    assert [ast.unparse(n) for n in lists if not any(isinstance(e, ast.Constant) and e.value == '-B'
                                                    for e in n.elts)] == []
