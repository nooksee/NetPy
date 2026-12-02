import os

from netpy_build import running


def test_netbeans_java_and_launcher_shells_are_seen():
    assert running.classify(['/x/jdk/bin/java', '-Dnetbeans.home=/opt/netpy/platform', 'org.netbeans.Main']) == 'java'
    assert running.classify(['/bin/sh', '/opt/netpy/platform/lib/nbexec', '--jdkhome']) == 'sh'
    assert running.classify(['bash', '/opt/netpy/bin/netbeans']) == 'bash'


def test_a_check_cannot_match_itself_or_its_shell():
    # 2026-12-01: a check that grepped whole command lines matched the shell running it
    assert running.classify(['python3', '-I', 'nbrunning.py', '/opt/netpy']) is None
    assert running.classify(['bash', '-c', 'python3 nbrunning.py /opt/netpy/bin/netbeans']) is None
    assert running.classify(['bash', '/pkg/install.sh', '--prefix', '/opt/netpy']) is None
    assert running.classify(['grep', 'org.netbeans.Main']) is None


def test_with_a_root_only_that_install_counts(tmp_path):
    root = tmp_path / 'netpy'
    (root / 'platform').mkdir(parents=True)
    other = tmp_path / 'netbeans'
    assert running.classify(['java', '-Dnetbeans.home=%s/platform' % root, 'org.netbeans.Main'], str(root)) == 'java'
    assert running.classify(['java', '-Dnetbeans.home=%s/platform' % other, 'org.netbeans.Main'], str(root)) is None


def test_only_its_own_process_is_skipped():
    # an ancestor (a NetPy whose terminal runs the check) must stay visible
    seen = {pid for pid, _ in running.cmdlines()}
    assert os.getppid() in seen
    assert os.getpid() not in {pid for pid, _ in running.cmdlines(skip=(os.getpid(),))}


def test_netbeans_pids_sees_a_netbeans_parent(monkeypatch):
    # run from a terminal inside NetPy, NetPy's java is an ancestor of the check and must be reported
    parent = os.getppid()
    fake = [(os.getpid(), ['python3', 'nbrunning.py']), (parent, ['java', 'org.netbeans.Main'])]
    monkeypatch.setattr(running, 'cmdlines', lambda skip=(): [(p, a) for p, a in fake if p not in skip])
    assert running.netbeans_pids() == [(parent, 'java')]
