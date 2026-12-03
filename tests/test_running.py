import errno
import io
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time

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


def started(argv, ready, **kw):
    """A process in a session of its own, once ready(p) holds (up to 20 seconds): no fixed wait, which a busy machine
    outruns."""
    p = subprocess.Popen(argv, start_new_session=True, **kw)
    end = time.monotonic() + 20
    while not ready(p):
        if p.poll() is not None or time.monotonic() > end:
            stop(p)
            raise AssertionError('the process did not get ready: %r' % (argv,))
        time.sleep(0.02)
    return p


def stop(p):
    try:
        os.killpg(p.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    p.wait()


def holding(path):
    """Ready once the process holds path open or mapped, as the kernel names it."""
    return lambda p: str(path) in running.kernel_paths(p.pid)


def launcher(tmp_path, door='door'):
    """An install whose launcher sleeps, and a link to it, door (a name in tmp_path)."""
    root = tmp_path / 'netpy'
    (root / 'bin').mkdir(parents=True)
    (root / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    door = tmp_path / door
    door.symlink_to(root)
    return root, door


def a_door_name():
    """A name for a door that no host folder carries: a fixed prefix and a random token, made for each test."""
    return 'door-' + secrets.token_hex(8)


def through(door):
    """through(path, kw): whether a call names door or a name through it. door's own name is one no host folder
    carries (a_door_name), so a call is recorded when any name in its path is door's name, whatever comes before
    it: the kernel follows door just the same after one of its own links (/proc/PID/task/TID/root, /dev/fd/N, a
    relative climb to /proc/self/root), which no comparison of the text with door's whole path would see. A call is
    recorded as well when the folder its dir_fd is, or the file a descriptor given in place of a path is, as the
    kernel names it (the descriptor's own link, read with the real readlink), is door or lies below it. And the path
    is taken from that folder or from the working folder, made whole, and walked as the kernel walks it, a name at a
    time: the call goes through the door if, after any name, the names walked are door's own or lie below it.
    Nothing is made normal first: the kernel reaches the '..' of door/.. through the door, so a '..' takes away the
    last name only after the names before it have been compared, and '.' is passed over. door is compared both as
    given and with its folder as the kernel names it. Made before any hook is set, it calls none."""
    name, readlink, getcwd = door.name, os.readlink, os.getcwd
    forms = [[n for n in f.split('/') if n] for f in {str(door), os.path.join(os.path.realpath(door.parent), name)}]

    def below(names):
        return any(names[:len(f)] == f for f in forms)

    def held(fd):   # what a descriptor is, as the kernel names it; None when it is no descriptor
        try:
            return readlink('/proc/self/fd/%d' % fd)
        except (OSError, OverflowError):
            return None

    def named(path, kw):
        dfd = kw.get('dir_fd')
        for fd in (dfd, path):
            if isinstance(fd, int) and below([n for n in (held(fd) or '').split('/') if n]):
                return True
        if not isinstance(path, (str, bytes, os.PathLike)):
            return False
        text = os.fsdecode(path)
        if name in text.split('/'):
            return True
        base = held(dfd) if isinstance(dfd, int) else getcwd()
        if base is None:
            return False   # no folder to start from: the call itself fails, and looks up nothing
        walked = []
        for n in os.path.join(base, text).split('/'):
            if n in ('', '.'):
                continue
            if n == '..':
                if walked:
                    walked.pop()   # the names up to here were compared as each was walked
                continue
            walked.append(n)
            if below(walked):
                return True
        return False
    return named


def test_the_kernel_names_what_a_process_runs_and_has_open(tmp_path):
    root, door = launcher(tmp_path)
    p = started(['bash', str(door / 'bin' / 'netbeans')], holding(root / 'bin' / 'netbeans'))
    try:
        paths = running.kernel_paths(p.pid)
        # bash holds its script open: the kernel names it where it is, the link already resolved
        assert str(root / 'bin' / 'netbeans') in paths
        assert os.path.realpath(shutil.which('bash')) in paths
    finally:
        stop(p)


def test_through_root_a_path_in_the_arguments_is_never_touched_but_the_kernel_is_asked(tmp_path, monkeypatch):
    root, door = launcher(tmp_path, a_door_name())
    argv = ['bash', str(door / 'bin' / 'netbeans')]
    p = started(argv, holding(root / 'bin' / 'netbeans'))
    try:
        # any call that would look up a name through the door fails the test: realpath, stat, lstat, readlink,
        # exists, open, listdir, scandir and access, whatever spelling
        touched = []
        named = through(door)   # this test's door, by a name made for it that no host folder carries

        def guard(fn):
            def wrapped(path, *a, **kw):
                if named(path, kw):
                    touched.append((fn.__name__, path))
                return fn(path, *a, **kw)
            return wrapped
        for mod, name in ((os.path, 'realpath'), (os.path, 'exists'), (os.path, 'lexists'), (os.path, 'isdir'),
                          (os, 'stat'), (os, 'lstat'), (os, 'readlink'), (os, 'listdir'), (os, 'scandir'),
                          (os, 'access'), (os, 'open')):
            monkeypatch.setattr(mod, name, guard(getattr(mod, name)))
        assert running.classify(argv, str(root), follow=False) is None        # the text alone: not the install
        assert running.classify(argv, str(root), p.pid, follow=False) == 'bash'   # the kernel: the install
        assert touched == []
        assert running.classify(argv, str(root), follow=True) == 'bash'       # as the user: followed
        assert touched, 'the guard saw nothing at all, so it guards nothing'
    finally:
        stop(p)


def test_a_java_is_known_by_the_program_it_runs(tmp_path):
    # the program lies in the install; the arguments name nothing there
    root = tmp_path / 'netpy'
    (root / 'jdk' / 'bin').mkdir(parents=True)
    java = root / 'jdk' / 'bin' / 'java'
    shutil.copy2(os.path.realpath(shutil.which('bash')), java)   # a stand-in that stays itself while it waits
    door = tmp_path / 'door'
    door.symlink_to(root)
    argv = ['java', '-c', 'sleep 60; :', 'org.netbeans.Main']
    p = started(argv, holding(java), executable=str(door / 'jdk' / 'bin' / 'java'))
    try:
        assert running.classify(argv, str(root), p.pid, follow=False) == 'java'
        assert running.classify(argv, str(tmp_path / 'other'), p.pid, follow=False) is None
    finally:
        stop(p)


MAPPER = ('import mmap, os, sys, time\n'
          'fd = os.open(sys.argv[1], os.O_RDONLY)\n'
          'm = mmap.mmap(fd, 0, prot=mmap.PROT_READ, trackfd=False)   # no fd of its own: only the mapping\n'
          'os.close(fd)\n'
          'print("ready", flush=True)\n'
          'time.sleep(60)\n')


def mapper(path):
    p = started([sys.executable, '-I', '-c', MAPPER, str(path)], lambda p: p.stdout.readline() == b'ready\n',
                stdout=subprocess.PIPE)
    fds = [os.readlink('/proc/%d/fd/%s' % (p.pid, fd)) for fd in os.listdir('/proc/%d/fd' % p.pid)]
    assert str(path) not in fds, 'the file is open as well as mapped, so this would not test the mapping'
    return p


def test_a_file_only_mapped_is_seen(tmp_path):
    root = tmp_path / 'netpy'
    root.mkdir()
    jar = root / 'boot.jar'
    jar.write_bytes(b'x' * 4096)
    p = mapper(jar)
    try:
        assert str(jar) in running.kernel_paths(p.pid)
        assert (os.major(jar.stat().st_dev), os.minor(jar.stat().st_dev), jar.stat().st_ino) in running.kernel_ids(p.pid)
    finally:
        stop(p)


def test_a_file_removed_while_open_is_named_without_the_kernel_s_mark(tmp_path):
    f = tmp_path / 'gone.txt'
    with open(f, 'w') as handle:
        f.unlink()
        paths = running.kernel_paths(os.getpid())
        assert str(f) in paths and not any(q.endswith(' (deleted)') for q in paths)
        handle.write('')


def test_a_process_that_is_gone_gives_nothing_and_no_failure():
    gone = 1 << 30   # no such process
    assert running.kernel_paths(gone, strict=True) == []
    assert running.kernel_ids(gone, strict=True) == set()


def test_through_root_a_process_whose_entries_may_not_be_read_fails_the_check(monkeypatch):
    # a root without CAP_SYS_PTRACE (in a container) may not read another account's /proc/PID/fd: never "none"
    def refused(path, *a, **kw):
        raise PermissionError(errno.EACCES, 'Permission denied', path)
    monkeypatch.setattr(os, 'readlink', refused)
    monkeypatch.setattr(os, 'listdir', refused)
    monkeypatch.setattr(running, '_read', refused)
    monkeypatch.setattr(running, '_opened', refused)   # maps and mountinfo, read line by line
    for fn in (running.kernel_paths, running.kernel_ids):
        assert not fn(os.getpid())   # as a user: another account's process, judged by its arguments
        try:
            fn(os.getpid(), strict=True)
        except running.Unchecked:
            pass
        else:
            raise AssertionError('%s passed a process it could not read' % fn.__name__)
    argv = ['bash', '/home/alice/np/bin/netbeans']
    try:
        running.classify(argv, '/opt/netpy', os.getpid(), follow=False)
    except running.Unchecked:
        pass
    else:
        raise AssertionError('classify passed a process it could not read')
    assert running.classify(argv, '/opt/netpy', os.getpid(), follow=True) is None


def test_the_kernel_gives_each_open_file_s_identity(tmp_path):
    f = tmp_path / 'held.jar'
    f.write_bytes(b'x')
    st = f.stat()
    with open(f, 'rb'):
        assert (os.major(st.st_dev), os.minor(st.st_dev), st.st_ino) in running.kernel_ids(os.getpid())


def test_an_install_s_files_are_walked_without_following_links(tmp_path):
    root = tmp_path / 'netpy'
    (root / 'platform' / 'lib').mkdir(parents=True)
    (root / 'platform' / 'lib' / 'boot.jar').write_bytes(b'x')
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    (elsewhere / 'secret').write_bytes(b'y')
    (root / 'to-elsewhere').symlink_to(elsewhere)
    (root / 'to-secret').symlink_to(elsewhere / 'secret')

    def ident(p):
        st = p.stat()
        return os.major(st.st_dev), os.minor(st.st_dev), st.st_ino
    ids = running.file_ids(str(root))
    assert ident(root / 'platform' / 'lib' / 'boot.jar') in ids
    assert ident(elsewhere / 'secret') not in ids
    assert running.file_ids(str(tmp_path / 'not-there')) == set()


def test_a_netpy_in_another_mount_namespace_is_known_by_its_files(tmp_path):
    # a container (or toolbox, or bind mount) that shows the install under another name: by name the kernel says
    # .../run/np/bin/netbeans, which is not in the install; by identity it is the install's own launcher
    root, door = launcher(tmp_path)
    seen_as = tmp_path / 'ctr' / 'run' / 'np'
    seen_as.mkdir(parents=True)
    code = 'mount --bind "$1" "$2" && exec bash "$2/bin/netbeans"'
    argv = ['unshare', '-r', '-m', 'bash', '-c', code, 'x', str(root), str(seen_as)]
    if subprocess.run(['unshare', '-r', '-m', 'true'], capture_output=True).returncode != 0:
        import pytest
        pytest.skip('this system lets no user make a mount namespace')
    p = started(argv, lambda p: str(seen_as / 'bin' / 'netbeans') in running.kernel_paths(p.pid))
    try:
        named = ['bash', str(seen_as / 'bin' / 'netbeans')]
        assert not any(running.within(q, str(root)) for q in running.kernel_paths(p.pid))
        assert running.classify(named, str(root), p.pid, follow=False) == 'bash'
        assert running.classify(named, str(root), p.pid, follow=True) == 'bash'
        assert running.classify(named, str(tmp_path / 'other'), p.pid, follow=False) is None
    finally:
        stop(p)


def test_by_default_root_does_not_follow_and_others_do(monkeypatch):
    seen = []
    monkeypatch.setattr(running, 'cmdlines', lambda skip=(): [(1, ['bash', '/x/bin/netbeans'])])
    monkeypatch.setattr(running, 'classify', lambda argv, root, pid, follow: seen.append(follow))
    monkeypatch.setattr(os, 'geteuid', lambda: 0)
    running.netbeans_pids('/opt/netpy')
    monkeypatch.setattr(os, 'geteuid', lambda: 1000)
    running.netbeans_pids('/opt/netpy')
    assert seen == [False, True]


def test_its_answers_running_none_and_could_not_check(monkeypatch, capsys):
    monkeypatch.setattr(running, 'netbeans_pids', lambda root=None: [(42, 'java')])
    assert running.main(['/opt/netpy']) == 0 and '42 java' in capsys.readouterr().out
    monkeypatch.setattr(running, 'netbeans_pids', lambda root=None: [])
    assert running.main(['/opt/netpy']) == running.NONE == 10

    def broken(*a, **kw):
        raise OSError(5, 'Input/output error')
    monkeypatch.setattr(running, 'netbeans_pids', broken)
    assert running.main(['/opt/netpy']) == 2
    assert 'could not be read' in capsys.readouterr().err


def test_none_is_an_answer_python_never_gives_by_itself(tmp_path):
    # a copy cut short by more than its last line feed, or not there at all, must never read as "none" (cut here at
    # half its length)
    cut = tmp_path / 'nbrunning.py'
    text = (open(running.__file__).read())
    cut.write_text(text[:len(text) // 2])
    for script in (cut, tmp_path / 'missing.py'):
        rc = subprocess.run([sys.executable, '-I', str(script), '/opt/netpy'], capture_output=True).returncode
        assert rc not in (0, running.NONE), rc


def test_as_a_program_a_name_that_is_not_utf8_is_read(tmp_path):
    root = tmp_path / 'netpy'
    (root / 'bin').mkdir(parents=True)
    (root / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    door = tmp_path / os.fsdecode(b'door\xff')
    door.symlink_to(root)
    p = started(['bash', os.fsencode(str(door / 'bin' / 'netbeans'))], holding(root / 'bin' / 'netbeans'))
    try:
        r = subprocess.run([sys.executable, '-I', running.__file__, str(root)], capture_output=True,
                           env={'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'})
        assert r.returncode == 0 and b'%d bash' % p.pid in r.stdout, r
        r = subprocess.run([sys.executable, '-I', running.__file__, str(tmp_path / 'other')], capture_output=True,
                           env={'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'})
        assert r.returncode == running.NONE, r
    finally:
        stop(p)


# ---- round 11: the walk follows nothing and opens no file; root vets the install for itself; less of /proc read

import json
import re
import select
import socket


def install_with_links(tmp_path):
    """An install holding a link to a folder elsewhere and one to a file there; elsewhere holds a secret."""
    root = tmp_path / 'netpy'
    (root / 'platform' / 'lib').mkdir(parents=True)
    (root / 'platform' / 'lib' / 'boot.jar').write_bytes(b'x')
    elsewhere = tmp_path / 'elsewhere'
    (elsewhere / 'deeper').mkdir(parents=True)
    (elsewhere / 'secret').write_bytes(b'y')
    (root / 'to-elsewhere').symlink_to(elsewhere)
    (root / 'platform' / 'to-secret').symlink_to(elsewhere / 'secret')
    return root, elsewhere


def ident(p):
    st = os.lstat(p)
    return os.major(st.st_dev), os.minor(st.st_dev), st.st_ino


def folder(p):
    """A folder known by its device and inode, whatever its name."""
    st = os.lstat(p)
    return st.st_dev, st.st_ino


def recording(monkeypatch):
    """Every os.open (name, flags, and the folder its dir_fd is, by device and inode, or None) and os.stat (name,
    whether it follows) made from here on. A name is the folder's own only in that folder: a host folder of the same
    name above tmp_path is another one."""
    calls = []
    real_open, real_stat = os.open, os.stat

    def opened(path, flags, *a, **kw):
        dfd = kw.get('dir_fd')
        st = None if dfd is None else os.fstat(dfd)
        calls.append(('open', path if isinstance(path, int) else os.fsdecode(path), flags,
                      None if st is None else (st.st_dev, st.st_ino)))
        return real_open(path, flags, *a, **kw)

    def stat(path, *a, follow_symlinks=True, **kw):
        calls.append(('stat', path if isinstance(path, int) else os.fsdecode(path), follow_symlinks))
        return real_stat(path, *a, follow_symlinks=follow_symlinks, **kw)
    monkeypatch.setattr(os, 'open', opened)
    monkeypatch.setattr(os, 'stat', stat)
    return calls


def test_the_walk_opens_no_link_and_nothing_a_link_leads_to(tmp_path, monkeypatch):
    # round 10's os.fwalk stat'ed through each link and opened each link to a folder (without O_NOFOLLOW)
    root, elsewhere = install_with_links(tmp_path)
    in_root = folder(root)
    # each link, by its name in the folder that holds it or by its whole name (a host folder of the same name above
    # tmp_path is passed on the way and is not it)
    links = {('to-elsewhere', in_root), ('to-secret', folder(root / 'platform'))}
    whole = (str(root / 'to-elsewhere'), str(root / 'platform' / 'to-secret'))
    calls = recording(monkeypatch)
    ids = running.file_ids(str(root))
    monkeypatch.undo()
    opens = [c for c in calls if c[0] == 'open']
    assert [c for c in opens if c[1] == 'platform' and c[3] == in_root], \
        'no folder of the install was opened, so this shows nothing'
    assert all(c[2] & os.O_NOFOLLOW and c[2] & os.O_DIRECTORY for c in opens), opens
    assert not [c for c in opens if (c[1], c[3]) in links or c[1] in whole], opens
    assert not [c for c in calls if c[0] == 'stat' and c[2]], 'a stat that follows a link: %r' % calls
    assert ident(root / 'platform' / 'lib' / 'boot.jar') in ids and ident(elsewhere / 'secret') not in ids


def test_through_root_an_install_given_through_a_link_is_not_walked(tmp_path, monkeypatch):
    # root takes the prefix as given: a link at the top is neither resolved (realpath) nor opened, and the install
    # it leads to is not walked; the name stays the name given
    root, _ = install_with_links(tmp_path)
    door = tmp_path / 'door'
    door.symlink_to(root)
    monkeypatch.setattr(os, 'geteuid', lambda: 0)
    resolved = []
    real = os.path.realpath
    monkeypatch.setattr(os.path, 'realpath', lambda p, *a, **kw: resolved.append(p) or real(p, *a, **kw))
    in_tmp, in_root = folder(tmp_path), folder(root)
    calls = recording(monkeypatch)
    inst = running.Install(str(door))
    assert inst.path == str(door) and resolved == []
    assert inst.ids() == set()
    # the door, the install and its folder, by their names in tmp_path and in the install (the folders of the same
    # names above tmp_path, if any, are passed on the way and are not these), or by their whole names
    assert not [c for c in calls if c[0] == 'open' and (c[1] in ('door', 'netpy', 'platform')
                                                        and c[3] in (in_tmp, in_root)
                                                        or c[1] in (str(door), str(root)))], calls


NS_HEAD = r"""
import ctypes, importlib.util, json, os, struct, subprocess, sys
spec = importlib.util.spec_from_file_location("r", sys.argv[1])
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)
W = sys.argv[2]   # a tmpfs of this mount namespace's own: nothing outside it sees, or opens, what is in it
libc = ctypes.CDLL(None, use_errno=True)
ino = libc.inotify_init1(os.O_NONBLOCK | os.O_CLOEXEC)
names = {}
def watch(p):
    wd = libc.inotify_add_watch(ino, os.fsencode(p), 0x20)   # IN_OPEN
    assert wd >= 0, p
    names[wd] = p
def seen():
    out = []
    while True:
        try:
            buf = os.read(ino, 65536)
        except BlockingIOError:
            return out
        i = 0
        while i < len(buf):
            wd, mask, _, n = struct.unpack_from("iIII", buf, i)
            name = buf[i + 16:i + 16 + n].rstrip(b"\0").decode()
            out.append(os.path.join(names[wd], name) if name else names[wd])
            i += 16 + n
def ids(p):
    try:
        return sorted(list(x) for x in r.Install(p).ids())
    except r.Unchecked as e:
        return "could not be checked: %s" % e
def ident(p):
    st = os.lstat(p)
    return [os.major(st.st_dev), os.minor(st.st_dev), st.st_ino]
def key(p):   # a folder known by its device and inode, whatever its name
    st = os.lstat(p)
    return (st.st_dev, st.st_ino)
def at(dir_fd, k):   # dir_fd is that very folder: a host folder of the same name above W is another one
    st = os.fstat(dir_fd)
    return (st.st_dev, st.st_ino) == k
def own_fs(p):   # p made a file system of its own (a tmpfs), as what an automount brings up is: another device
    os.mkdir(p)
    assert libc.mount(b"tmpfs", os.fsencode(p), b"tmpfs", 0, b"mode=0755") == 0, ctypes.get_errno()
    assert os.lstat(p).st_dev != os.lstat(W).st_dev, p
"""
NS_ROOT = NS_HEAD + r"""
root, els = W + "/netpy", W + "/elsewhere"
plat, lib = root + "/platform", root + "/platform/lib"
for d in (root, plat, lib, els, els + "/deeper"):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(lib + "/boot.jar", "wb").close()
open(els + "/secret", "wb").close()
os.symlink(els, root + "/to-elsewhere")
os.symlink(els + "/secret", plat + "/to-secret")
os.symlink(root, W + "/door")
for p in (root, plat, els, els + "/deeper"):
    watch(p)
out = {"uid": os.geteuid(), "jar": ident(lib + "/boot.jar"), "secret": ident(els + "/secret")}
out["closed"] = [ids(root), seen()]
out["door"] = [ids(W + "/door"), seen()]
os.chmod(root, 0o777)
out["open top"] = [ids(root), seen()]
os.chmod(root, 0o755)
os.chmod(plat, 0o777)
out["open inside"] = [ids(root), seen()]
print(json.dumps(out))
"""


def in_namespace(tmp_path, code):
    """code, run by the root of a user and mount namespace of its own (this account is root there), with running.py
    of this tree as its first argument and, as its second, a tmpfs only that namespace sees; its printed JSON, or a
    skip where this system allows no such namespace."""
    flags = ('-r', '-m')
    if subprocess.run(['unshare', *flags, 'true'], capture_output=True).returncode != 0:
        import pytest
        pytest.skip('this system lets no user make a user and mount namespace (unshare -r -m)')
    w = tmp_path / 'ns'
    w.mkdir()
    p = subprocess.run(['unshare', *flags, 'bash', '-c', 'mount -t tmpfs -o mode=0755 tmpfs "$1" && exec "$2" -I -B -c "$3" "$4" "$1"',
                        '-', str(w), sys.executable, code, running.__file__], capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stdout + p.stderr
    return json.loads(p.stdout)


def test_through_root_the_walk_is_made_only_in_an_install_root_alone_may_change(tmp_path):
    r = in_namespace(tmp_path, NS_ROOT)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    # root's, closed to others: walked, and nothing a link leads to opened
    ids, seen = r['closed']
    assert r['jar'] in ids and r['secret'] not in ids, r
    assert w + '/netpy/platform' in seen and not [p for p in seen if p.startswith(w + '/elsewhere')], seen
    # given through a link: as given, not such an install; no walk, nothing opened
    assert r['door'] == [[], []], r['door']
    # the prefix writable by others: not root's alone; no walk, nothing opened
    assert r['open top'] == [[], []], r['open top']
    # a folder inside that others may change: could not be checked, and that folder is not opened
    ids, seen = r['open inside']
    assert isinstance(ids, str) and 'could not be checked' in ids and w + '/netpy/platform ' in ids, r['open inside']
    assert w + '/netpy/platform' not in seen, seen


def test_fdinfo_is_read_only_for_a_descriptor_whose_link_is_a_whole_path(tmp_path, monkeypatch):
    # reading an epoll's fdinfo can hold the reader as long as another account likes (a FUSE file in the set)
    held = tmp_path / 'held.jar'
    held.write_bytes(b'x')
    ep = select.epoll()
    rp, wp = os.pipe()
    sock = socket.socket()
    f = open(held, 'rb')
    e, s, h = ep.fileno(), sock.fileno(), f.fileno()
    read = []
    real = running._read
    monkeypatch.setattr(running, '_read', lambda path: read.append(path) or real(path))
    try:
        ids = running.kernel_ids(os.getpid())
        texts = {n: os.readlink('/proc/self/fd/%d' % n) for n in (e, rp, s, h)}
    finally:
        for c in (ep.close, sock.close, f.close):
            c()
        os.close(rp)
        os.close(wp)
    # this process's fdinfo, by its whole name: not any path that merely holds '/fdinfo/'
    mine = re.compile(r'/proc/(?:%d|self)/fdinfo/(\d+)' % os.getpid())
    fdinfo = {int(m.group(1)) for m in (mine.fullmatch(os.fsdecode(p)) for p in read) if m}
    assert e not in fdinfo and rp not in fdinfo and s not in fdinfo, (fdinfo, texts)
    assert h in fdinfo and ident(held) in ids   # the control: a whole path is read
    assert texts[e].startswith('anon_inode:') and texts[rp].startswith('pipe:') and texts[s].startswith('socket:')


def test_maps_are_split_at_the_line_feed_only(tmp_path):
    # a carriage return in a folder name is part of the name: splitlines() cut it there, lost the file and could
    # forge a line of its own
    odd = tmp_path / 'a\r7f0000000000-7f0000001000 r--p 00000000 00:00 0 ' / 'opt' / 'forged'
    odd.mkdir(parents=True)
    jar = odd / 'boot.jar'
    jar.write_bytes(b'x' * 4096)
    p = mapper(jar)
    try:
        paths = running.kernel_paths(p.pid)
        assert str(jar) in paths
        assert not [q for q in paths if q.startswith('/opt/forged')], paths
    finally:
        stop(p)


def test_a_root_that_may_not_read_proc_1_cannot_check(monkeypatch, capsys):
    # /proc mounted with hidepid hides every process root has no power over; where process 1 is one of them: never
    # "none" (a root that reads process 1 may still not see every process: the known limits)
    monkeypatch.setattr(os, 'geteuid', lambda: 0)
    monkeypatch.setattr(running, 'cmdlines', lambda skip=(): iter([]))   # what such a root sees: nothing
    real = running._read

    def hidden(path):
        if path == '/proc/1/cmdline':
            raise FileNotFoundError(errno.ENOENT, 'No such file or directory', path)
        return real(path)
    monkeypatch.setattr(running, '_read', hidden)
    assert running.main(['/opt/netpy']) == 2
    assert '/proc/1/cmdline' in capsys.readouterr().err
    monkeypatch.setattr(running, '_read', lambda path: b'/sbin/init\0' if path == '/proc/1/cmdline' else real(path))
    assert running.main(['/opt/netpy']) == running.NONE   # the control: a root that may read it


HIDEPID = r'''
set -u
W=$1; CHECK=$2
mount -t proc -o hidepid=invisible proc /proc 2>/dev/null || { echo "skip: /proc could not be mounted with hidepid"; exit 0; }
bash "$W/netpy/bin/netbeans" > /dev/null 2>&1 < /dev/null &
S=$!
for i in $(seq 400); do [ -e /proc/$S/fd/255 ] && break; sleep 0.05; done
[ -e /proc/$S/fd/255 ] || { echo "the stand-in did not start"; exit 1; }
# the check, as root of this namespace without CAP_SYS_PTRACE: pid 1 and the stand-in keep it, so both are hidden
setpriv --inh-caps -sys_ptrace --bounding-set -sys_ptrace "$PYTHON" -I -B "$CHECK" "$W/netpy" > "$W/out" 2>&1 && rc=0 || rc=$?
alive=no; [ -e /proc/$S ] && alive=yes
kill -KILL $S
echo "rc=$rc alive=$alive $(head -c 300 "$W/out")"
'''


def test_under_hidepid_a_root_that_cannot_see_pid_1_cannot_check(tmp_path):
    flags = ('-r', '-m', '-p', '-f', '--mount-proc')
    if subprocess.run(['unshare', *flags, 'true'], capture_output=True).returncode != 0 or not shutil.which('setpriv'):
        import pytest
        pytest.skip('this system lets no user make a user, mount and process namespace, or has no setpriv')
    root = tmp_path / 'netpy'
    (root / 'bin').mkdir(parents=True)
    (root / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    script = tmp_path / 'hidepid.sh'
    script.write_text(HIDEPID)
    r = subprocess.run(['unshare', *flags, 'bash', str(script), str(tmp_path), running.__file__], capture_output=True,
                       text=True, timeout=120, env={'PATH': '/usr/bin:/bin', 'PYTHON': sys.executable})
    if r.stdout.startswith('skip:'):
        import pytest
        pytest.skip(r.stdout.strip())
    # the stand-in ran from the install all along, and the check, which could not see it, did not say "none"
    assert r.returncode == 0 and 'alive=yes' in r.stdout, r.stdout + r.stderr
    assert 'rc=2 ' in r.stdout and '/proc/1/cmdline' in r.stdout, r.stdout + r.stderr


PROC_LINK = re.compile(r'^/proc/(\d+|self|thread-self)/(fd/\d+|exe|cwd|root)(/|$)')


def test_through_root_neither_a_name_through_a_door_nor_a_proc_link_is_opened_or_stat_ed(tmp_path, monkeypatch):
    # the round-10 guard missed the builtin open() and a stat through the kernel's own link (/proc/PID/fd/N)
    import builtins
    root, door = launcher(tmp_path, a_door_name())
    argv = ['bash', str(door / 'bin' / 'netbeans')]
    p = started(argv, holding(root / 'bin' / 'netbeans'))
    try:
        touched = []
        named = through(door)   # this test's door, by a name made for it that no host folder carries

        def guard(fn, name):
            def wrapped(path, *a, **kw):
                text = os.fsdecode(path) if isinstance(path, (str, bytes, os.PathLike)) else ''
                if named(path, kw) or (name != 'readlink' and PROC_LINK.match(text)):
                    touched.append((name, text))
                return fn(path, *a, **kw)
            return wrapped
        for mod, name in ((os.path, 'realpath'), (os.path, 'exists'), (os.path, 'lexists'), (os.path, 'isdir'),
                          (os, 'stat'), (os, 'lstat'), (os, 'readlink'), (os, 'listdir'), (os, 'scandir'),
                          (os, 'access'), (os, 'open'), (builtins, 'open')):
            monkeypatch.setattr(mod, name, guard(getattr(mod, name), name))
        assert running.classify(argv, str(root), p.pid, follow=False) == 'bash'
        assert running.classify(['bash', '/x/bin/netbeans'], str(tmp_path / 'other'), p.pid, follow=False) is None
        assert touched == []
        os.stat('/proc/%d/fd/255' % p.pid)
        builtins.open(str(door / 'bin' / 'netbeans')).close()
        assert len(touched) == 2, 'the guard saw nothing at all, so it guards nothing'
    finally:
        stop(p)


def test_a_copy_cut_short_at_a_line_never_reads_as_none_nor_once_its_guard_is_set_as_running(tmp_path):
    # cut at a line, a copy may parse and run nothing of the check: round 10 then ended with 0 ("running") at 205 of
    # 1382 places. Every cut at a line boundary is run: none may end with 10 ("none"), and none made after the guard
    # is set may end with 0. A copy cut before that (the empty file, after the imports) runs nothing at all and ends
    # with 0, "running", a refusal too: the docstring and the README say so, and the empty file shows it
    import concurrent.futures
    lines = open(running.__file__).read().splitlines(keepends=True)
    guard = next((i for i, l in enumerate(lines) if 'atexit.register(' in l), None)
    assert guard is not None, 'no guard: a copy cut short anywhere after its imports may end with 0'

    def answer(i):   # the first i lines alone: 0 is the empty file
        d = tmp_path / ('cut%d' % i)
        d.mkdir()
        (d / 'nbrunning.py').write_text(''.join(lines[:i]))
        return i, subprocess.run([sys.executable, '-I', '-B', str(d / 'nbrunning.py'), str(tmp_path / 'none')],
                                 capture_output=True).returncode
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        rcs = dict(pool.map(answer, range(len(lines))))
    assert len(rcs) == len(lines) > guard + 100
    assert [(i, rc) for i, rc in rcs.items() if rc == running.NONE] == []
    assert [(i + 1, lines[i].rstrip(), rc) for i, rc in rcs.items() if i > guard and rc == 0] == []
    assert rcs[0] == 0


# ---- round 11: the folders above the install are passed, never listed; "root's alone" is root's, and closed to the
# group as well as to others

def test_as_you_an_install_below_a_folder_you_may_pass_but_not_list_is_known_by_its_files(tmp_path):
    # a folder above the install that this account may pass but not list (mode --x): round 10's walk reached the
    # install through it, as any lookup by name does; one that opened every step for reading lost every file there,
    # and a NetPy known only by its files read as "none"
    above = tmp_path / 'w' / 'A'
    inst = above / 'inst'
    (inst / 'bin').mkdir(parents=True)
    (inst / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    other = tmp_path / 'w' / 'B' / 'bin'
    other.mkdir(parents=True)
    os.link(inst / 'bin' / 'netbeans', other / 'netbeans')   # the install's launcher under another name
    p = started(['bash', str(other / 'netbeans')], holding(other / 'netbeans'))
    answers = {}
    try:
        for mode in (0o700, 0o300):
            above.chmod(mode)
            r = subprocess.run([sys.executable, '-I', '-B', running.__file__, str(inst)], capture_output=True,
                               env={'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'})
            answers[oct(mode)] = (r.returncode, b'%d bash' % p.pid in r.stdout, r.stderr)
    finally:
        above.chmod(0o700)
        stop(p)
    assert answers['0o700'][:2] == (0, True), answers   # the control: a folder above it this account may list
    assert answers['0o300'][:2] == (0, True), answers


NS_LINK_ABOVE = NS_HEAD + r"""
real = W + "/real"
root, lib = real + "/netpy", real + "/netpy/lib"
for d in (real, root, lib):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(lib + "/boot.jar", "wb").close()
os.symlink(real, W + "/up")   # a link above the install
other = W + "/other"   # a folder that is not the one an lstat saw
for d in (other, other + "/netpy", other + "/netpy/lib"):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(other + "/netpy/lib/other.jar", "wb").close()
for p in (real, root, lib, other + "/netpy", other + "/netpy/lib"):
    watch(p)
out = {"uid": os.geteuid(), "jar": ident(lib + "/boot.jar")}
out["control"] = [ids(root), seen()]
out["link above"] = [ids(W + "/up/netpy"), seen()]
# a link put in place of a folder above the install between its lstat and its open: the lstat saw that folder; the
# lstat of "up" or "other" in W itself (a host folder of either name above W is passed as it is)
real_stat, in_w = os.stat, key(W)
def stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
    if path in ("up", "other") and dir_fd is not None and not follow_symlinks and at(dir_fd, in_w):
        return real_stat(real, follow_symlinks=False)
    return real_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
os.stat = stat
out["link swapped in above"] = [ids(W + "/up/netpy"), seen()]
# another folder put in place of a folder above the install between its lstat and its open
out["folder swapped in above"] = [ids(W + "/other/netpy"), seen()]
os.stat = real_stat
out["other control"] = [ids(W + "/other/netpy"), seen()]
print(json.dumps(out))
"""


def test_through_root_a_link_at_any_step_above_the_install_is_not_followed(tmp_path):
    # the folders above the install are opened for search alone (O_PATH), still with O_DIRECTORY|O_NOFOLLOW: a link
    # there, seen by its lstat or put there after it, ends the walk before anything is opened; a folder put in place
    # of a step after its lstat is passed through by its name, as any lookup by name passes it: of the folders from /
    # to the install, only the install itself is compared with its lstat
    r = in_namespace(tmp_path, NS_LINK_ABOVE)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    ids, seen = r['control']
    assert r['jar'] in ids and w + '/real/netpy/lib' in seen, r['control']
    assert r['link above'] == [[], []], r['link above']
    assert r['link swapped in above'] == [[], []], r['link swapped in above']
    ids, seen = r['folder swapped in above']   # the folder at that name is walked, as in the other control
    assert len(ids) == 1 and w + '/other/netpy/lib' in seen, r['folder swapped in above']
    ids, seen = r['other control']   # the same folder, its lstat not faked: walked
    assert len(ids) == 1 and w + '/other/netpy/lib' in seen, r['other control']


NS_MOUNT_ABOVE = NS_HEAD + r"""
src, am = W + "/src", W + "/am"
own_fs(src)
for d in (src + "/netpy", src + "/netpy/lib", am):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(src + "/netpy/lib/boot.jar", "wb").close()
out = {"uid": os.geteuid(), "jar": ident(src + "/netpy/lib/boot.jar")}
out["another device"] = os.lstat(src).st_dev != os.lstat(am).st_dev
# a mount that comes up at a step between its lstat and its open, as an automount does: the lstat does not start it,
# the open does, and the folder then at that name is another file system's (src, a tmpfs of its own: another
# device); the open of "am" in W itself (a host folder named "am" above W is passed as it is)
real_open, mounted, in_w = os.open, [], key(W)
def opened(path, flags, *a, dir_fd=None, **kw):
    if path == "am" and dir_fd is not None and at(dir_fd, in_w) and not mounted:
        assert libc.mount(os.fsencode(src), os.fsencode(am), None, 4096, None) == 0, ctypes.get_errno()
        mounted.append(1)
    return real_open(path, flags, *a, dir_fd=dir_fd, **kw)
os.open = opened
out["mount comes up above"] = ids(am + "/netpy")
os.open = real_open
out["mounted"] = len(mounted)
out["asked again"] = ids(am + "/netpy")
print(json.dumps(out))
"""


def test_through_root_a_mount_that_comes_up_at_a_step_while_it_is_looked_at_is_passed_and_the_install_walked(tmp_path):
    r = in_namespace(tmp_path, NS_MOUNT_ABOVE)
    assert r['uid'] == 0 and r['mounted'] == 1, r
    assert r['another device'], r   # what comes up is another file system, as with an automount
    assert r['mount comes up above'] == [r['jar']], r
    assert r['asked again'] == [r['jar']], r   # the control: once it is mounted, the install is walked


NS_STEPS_AS_YOU = NS_HEAD + r"""
def walked(p):   # the walk of an account other than root (as_root false), made here by the namespace's root
    return sorted(list(x) for x in r.file_ids(p, False))
src, am, real, other = W + "/src", W + "/am", W + "/real", W + "/other"
own_fs(src)
for d in (src + "/netpy", src + "/netpy/lib", am, real, real + "/netpy", real + "/netpy/lib",
          other, other + "/netpy", other + "/netpy/lib"):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(src + "/netpy/lib/boot.jar", "wb").close()
open(real + "/netpy/lib/real.jar", "wb").close()
open(other + "/netpy/lib/other.jar", "wb").close()
in_w = key(W)
out = {"jar": ident(src + "/netpy/lib/boot.jar"), "other": ident(other + "/netpy/lib/other.jar")}
out["another device"] = os.lstat(src).st_dev != os.lstat(am).st_dev
out["nothing mounted"] = walked(am + "/netpy")
# a mount that comes up at the step "am" in W between its lstat and its open, as an automount does: another file
# system (src, a tmpfs of its own), so the folder opened there has another device than the one the lstat saw
real_open, mounted = os.open, []
def opened(path, flags, *a, dir_fd=None, **kw):
    if path == "am" and dir_fd is not None and at(dir_fd, in_w) and not mounted:
        assert libc.mount(os.fsencode(src), os.fsencode(am), None, 4096, None) == 0, ctypes.get_errno()
        mounted.append(1)
    return real_open(path, flags, *a, dir_fd=dir_fd, **kw)
os.open = opened
out["mount comes up at a step"] = walked(am + "/netpy")
os.open = real_open
out["mounted"] = len(mounted)
out["asked again"] = walked(am + "/netpy")
# another folder put in place of the step "other" in W between its lstat and its open: the lstat saw "real"
watch(other + "/netpy/lib")
out["other control"] = [walked(other + "/netpy"), seen()]
real_stat = os.stat
def stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
    if path == "other" and dir_fd is not None and not follow_symlinks and at(dir_fd, in_w):
        return real_stat(real, follow_symlinks=False)
    return real_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
os.stat = stat
out["folder swapped in at a step"] = [walked(other + "/netpy"), seen()]
os.stat = real_stat
print(json.dumps(out))
"""


def test_as_you_a_mount_that_comes_up_at_a_step_while_it_is_looked_at_is_passed_and_the_install_walked(tmp_path):
    # answer C: for anyone, a folder above the install is passed by its name as it is when it is opened, and is not
    # compared with its lstat; only the install itself is. The walk here is not root's (as_root false), run in a user
    # and mount namespace, whose root alone may mount
    r = in_namespace(tmp_path, NS_STEPS_AS_YOU)
    assert r['nothing mounted'] == [], r   # the control: nothing there before the mount
    assert r['mounted'] == 1, r
    assert r['another device'], r   # what comes up is another file system, as with an automount
    assert r['mount comes up at a step'] == [r['jar']], r
    assert r['asked again'] == [r['jar']], r   # the control: once it is mounted, the install is walked


def test_as_you_a_folder_swapped_in_at_a_step_while_it_is_looked_at_is_passed_and_walked(tmp_path):
    # the same, for another folder put in place of a step above the install between its lstat and its open: the
    # folder at that name is walked, as it is with its lstat not faked
    r = in_namespace(tmp_path, NS_STEPS_AS_YOU)
    w = str(tmp_path / 'ns')
    assert r['other control'] == [[r['other']], [w + '/other/netpy/lib']], r['other control']
    ids, seen = r['folder swapped in at a step']
    assert ids == [r['other']] and w + '/other/netpy/lib' in seen, r['folder swapped in at a step']


NS_NOT_ROOTS = NS_HEAD + r"""
def walked(p):   # at most two files: a walk made in error stops there
    try:
        return sorted(list(x) for x in r.file_ids(p, True, limit=2))
    except r.Unchecked as e:
        return "could not be checked: %s" % e
theirs, root = W + "/theirs", W + "/netpy"
plat = root + "/platform"
for d in (theirs, root, plat):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(root + "/boot.jar", "wb").close()
out = {"uid": os.geteuid(), "jar": ident(root + "/boot.jar"), "ours": walked(root)}
# /usr is the real root's: to the root of a namespace that maps this account alone, it is no one's of its own
MS_BIND, MS_REC = 4096, 16384
for where in (theirs, plat):
    assert libc.mount(b"/usr", os.fsencode(where), None, MS_BIND | MS_REC, None) == 0, ctypes.get_errno()
st = os.lstat(theirs)
out["theirs"] = [st.st_uid, st.st_mode & 0o7777]
out["theirs as the prefix"] = walked(theirs)
out["theirs inside"] = walked(root)
print(json.dumps(out))
"""


def test_through_root_an_install_or_a_folder_in_it_that_is_not_root_s_is_not_walked(tmp_path):
    # closed to others is not enough: the prefix, and each folder inside, must be root's (a folder of another
    # account, closed to everyone else, is still theirs to change)
    r = in_namespace(tmp_path, NS_NOT_ROOTS)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    assert r['ours'] == [r['jar']], r   # the control: the same install, root's
    uid, mode = r['theirs']
    if uid == 0 or mode & 0o022:
        import pytest
        pytest.skip('/usr is not a folder of another owner, closed to group and others, in this namespace: %r' % r)
    assert r['theirs as the prefix'] == [], r
    t = r['theirs inside']
    assert isinstance(t, str) and 'could not be checked' in t and w + '/netpy/platform ' in t, r


NS_GROUP = NS_HEAD + r"""
root = W + "/netpy"
plat, lib = root + "/platform", root + "/platform/lib"
for d in (root, plat, lib):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(lib + "/boot.jar", "wb").close()
for p in (root, plat):
    watch(p)
out = {"uid": os.geteuid(), "jar": ident(lib + "/boot.jar")}
out["closed"] = [ids(root), seen()]
os.chmod(root, 0o775)
out["group top"] = [ids(root), seen()]
os.chmod(root, 0o755)
os.chmod(plat, 0o775)
out["group inside"] = [ids(root), seen()]
print(json.dumps(out))
"""


def test_through_root_an_install_or_a_folder_in_it_its_group_may_change_is_not_walked(tmp_path):
    r = in_namespace(tmp_path, NS_GROUP)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    ids, seen = r['closed']   # the control
    assert r['jar'] in ids and w + '/netpy/platform' in seen, r['closed']
    assert r['group top'] == [[], []], r['group top']
    ids, seen = r['group inside']
    assert isinstance(ids, str) and 'could not be checked' in ids and w + '/netpy/platform ' in ids, r['group inside']
    assert w + '/netpy/platform' not in seen, seen


# ---- round 11: the install itself is checked at its open, as it is at its lstat; and root's walk never passes over
# what it may not read

NS_TOP_SWAP = NS_HEAD + r"""
tops = {}
for name in ("real", "other", "opened"):
    top = W + "/" + name + "/netpy"
    for d in (W + "/" + name, top, top + "/lib"):
        os.mkdir(d)
        os.chmod(d, 0o755)
    open(top + "/lib/" + name + ".jar", "wb").close()
    watch(top + "/lib")
    tops[name] = top
os.chmod(tops["opened"], 0o777)
out = {"uid": os.geteuid(), "other": ident(tops["other"] + "/lib/other.jar")}
out["real control"] = [ids(tops["real"]), seen()]
out["other control"] = [ids(tops["other"]), seen()]
out["opened control"] = [ids(tops["opened"]), seen()]
# what the lstat of the install itself sees, while the open that follows it gets what is there then: the lstat of
# "netpy" in the folder that holds the install tried (a host folder named "netpy" above W is passed as it is)
lstat_sees, lstat_in = None, None
real_stat = os.stat
def stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
    if lstat_sees is not None and path == "netpy" and dir_fd is not None and not follow_symlinks \
            and at(dir_fd, lstat_in):
        return lstat_sees
    return real_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
os.stat = stat
# another folder put in place of the install between its lstat and its open: the lstat saw the install
lstat_in = key(W + "/other")
lstat_sees = real_stat(tops["real"], follow_symlinks=False)
out["folder swapped in"] = [ids(tops["other"]), seen()]
# the install opened to others between its lstat and its open: the lstat saw it closed
st = real_stat(tops["opened"], follow_symlinks=False)
lstat_in = key(W + "/opened")
lstat_sees = os.stat_result((st.st_mode & ~0o777 | 0o755,) + tuple(st)[1:])
out["opened since its lstat"] = [ids(tops["opened"]), seen()]
os.stat = real_stat
print(json.dumps(out))
"""


def test_the_install_itself_is_the_folder_its_lstat_saw_and_still_closed_when_it_is_opened(tmp_path, monkeypatch):
    # the install is looked at by lstat and then opened: another folder put in its place between the two is not
    # walked, for you or for root; and for root, an install opened to others between the two is not walked either
    real, other = tmp_path / 'real' / 'netpy', tmp_path / 'other' / 'netpy'
    for top in (real, other):
        (top / 'lib').mkdir(parents=True)
        (top / 'lib' / (top.parent.name + '.jar')).write_bytes(b'x')
    assert running.file_ids(str(other)) == {ident(other / 'lib' / 'other.jar')}   # the control
    real_stat = os.stat
    in_other = folder(other.parent)   # the lstat of "netpy" there (a host folder named "netpy" above is another one)

    def stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
        if path == 'netpy' and dir_fd is not None and not follow_symlinks and \
                (os.fstat(dir_fd).st_dev, os.fstat(dir_fd).st_ino) == in_other:
            return real_stat(real, follow_symlinks=False)
        return real_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
    monkeypatch.setattr(os, 'stat', stat)
    assert running.file_ids(str(other)) == set(), 'as you, a folder swapped in for the install was walked'
    monkeypatch.undo()
    r = in_namespace(tmp_path, NS_TOP_SWAP)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    ids, seen = r['real control']
    assert len(ids) == 1 and seen == [w + '/real/netpy/lib'], r['real control']
    assert r['other control'] == [[r['other']], [w + '/other/netpy/lib']], r['other control']
    assert r['opened control'] == [[], []], r['opened control']   # open to others: root makes no walk
    assert r['folder swapped in'] == [[], []], r['folder swapped in']
    assert r['opened since its lstat'] == [[], []], r['opened since its lstat']


NS_UNREADABLE = NS_HEAD + r"""
import contextlib, errno, io
root = W + "/netpy"
plat, lib = root + "/platform", root + "/platform/lib"
for d in (root, plat, lib):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(root + "/top.jar", "wb").close()
open(lib + "/boot.jar", "wb").close()
# the processes are not what is tried here: one NetBeans, named by no path of the install and holding a file that
# is not one of the install's, so that only the walk of the install can tell
r.sees_every_process = lambda: None
r.cmdlines = lambda skip=(): iter([(4190002, ["bash", "/elsewhere/bin/netbeans"])])
r.kernel_paths = lambda pid, strict=False: []
r.kernel_ids = lambda pid, strict=False: {(0, 0, 1)}
def answer():
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        rc = r.main([root])
    return [rc, err.getvalue()]
def walked_as_you():
    return sorted(list(x) for x in r.file_ids(root, False))
out = {"uid": os.geteuid(), "top": ident(root + "/top.jar"), "jar": ident(lib + "/boot.jar")}
out["control"] = answer()
# a folder inside the install that may not be listed
real_listdir = os.listdir
plat_id = (os.lstat(plat).st_dev, os.lstat(plat).st_ino)
def listdir(path="."):
    if isinstance(path, int) and (os.fstat(path).st_dev, os.fstat(path).st_ino) == plat_id:
        raise PermissionError(errno.EACCES, "Permission denied")
    return real_listdir(path)
os.listdir = listdir
out["unlisted"] = answer()
out["unlisted as you"] = walked_as_you()
os.listdir = real_listdir
# an entry inside the install that may not be looked at by lstat: "boot.jar" in the install's lib (a host folder
# named "boot.jar" above W is passed as it is)
real_stat, in_lib = os.stat, key(lib)
def stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
    if path == "boot.jar" and dir_fd is not None and at(dir_fd, in_lib):
        raise PermissionError(errno.EACCES, "Permission denied")
    return real_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
os.stat = stat
out["unstated"] = answer()
out["unstated as you"] = walked_as_you()
os.stat = real_stat
print(json.dumps(out))
"""


def test_through_root_a_folder_in_the_install_it_may_not_list_or_an_entry_it_may_not_lstat_cannot_check(tmp_path):
    # root's walk passes over nothing it may not read: what it may not read in the install is "could not be checked",
    # named; as anyone else it is passed over
    r = in_namespace(tmp_path, NS_UNREADABLE)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    assert r['control'] == [running.NONE, ''], r['control']   # the walk made, and no file of the install held
    rc, said = r['unlisted']
    assert rc == 2 and w + '/netpy/platform: Permission denied' in said, r['unlisted']
    assert r['unlisted as you'] == [r['top']], r['unlisted as you']
    rc, said = r['unstated']
    assert rc == 2 and w + '/netpy/platform/lib/boot.jar: Permission denied' in said, r['unstated']
    assert r['unstated as you'] == [r['top']], r['unstated as you']


NS_UNOPENED = NS_HEAD + r"""
import contextlib, errno, io
root = W + "/netpy"
plat, lib = root + "/platform", root + "/platform/lib"
for d in (root, plat, lib):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(root + "/top.jar", "wb").close()
open(lib + "/boot.jar", "wb").close()
# one NetBeans, named by no path of the install, that holds the install's boot.jar: only its device and inode, found
# by the walk of the install, tie it to the install
held = os.lstat(lib + "/boot.jar")
r.sees_every_process = lambda: None
r.cmdlines = lambda skip=(): iter([(4190002, ["bash", "/elsewhere/bin/netbeans"])])
r.kernel_paths = lambda pid, strict=False: []
r.kernel_ids = lambda pid, strict=False: {(os.major(held.st_dev), os.minor(held.st_dev), held.st_ino)}
def answer():
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        rc = r.main([root])
    return [rc, err.getvalue()]
out = {"uid": os.geteuid(), "control": answer()}
# the open of one folder, by its name in its parent, fails with an error that is not "gone"; the parent is the folder
# made here, known by its device and inode (a host folder of the same name above W is passed as it is)
real_open = os.open
def refusing(name, parent):
    k = key(parent)
    def opened(path, flags, *a, dir_fd=None, **kw):
        if path == name and dir_fd is not None and at(dir_fd, k):
            raise PermissionError(errno.EACCES, "Permission denied")
        return real_open(path, flags, *a, dir_fd=dir_fd, **kw)
    return opened
os.open = refusing("platform", root)
out["folder inside unopened"] = answer()
os.open = refusing("netpy", W)
out["install unopened"] = answer()
os.open = real_open
print(json.dumps(out))
"""


def test_through_root_a_folder_in_the_install_it_may_not_open_cannot_check(tmp_path):
    # a folder inside the install that root, having listed its parent and looked at it by lstat, may not open: "could
    # not be checked", named; passed over, it would hide the file a NetBeans holds there, and the answer be "none"
    r = in_namespace(tmp_path, NS_UNOPENED)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    assert r['control'] == [0, ''], r['control']   # the walk made, and the held file found by its device and inode
    rc, said = r['folder inside unopened']
    assert rc == 2 and w + '/netpy/platform: Permission denied' in said, r['folder inside unopened']


def test_through_root_an_install_it_may_not_open_cannot_check(tmp_path):
    # the install itself, root's and closed by its lstat, that root may not open, and not because it is gone or a
    # link put there since: "could not be checked", named; taken for no install, the walk would not be made, and the
    # answer be "none"
    r = in_namespace(tmp_path, NS_UNOPENED)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    assert r['control'] == [0, ''], r['control']   # the walk made, and the held file found by its device and inode
    rc, said = r['install unopened']
    assert rc == 2 and w + '/netpy: Permission denied' in said, r['install unopened']


NS_ABOVE_UNREAD = NS_HEAD + r"""
import contextlib, errno, io
step = W + "/step"
root, lib = step + "/netpy", step + "/netpy/lib"
for d in (step, root, lib):
    os.mkdir(d)
    os.chmod(d, 0o755)
open(lib + "/boot.jar", "wb").close()
# one NetBeans, named by no path of the install, that holds the install's boot.jar: only its device and inode, found
# by the walk of the install, tie it to the install
held = os.lstat(lib + "/boot.jar")
r.sees_every_process = lambda: None
r.cmdlines = lambda skip=(): iter([(4190002, ["bash", "/elsewhere/bin/netbeans"])])
r.kernel_paths = lambda pid, strict=False: []
r.kernel_ids = lambda pid, strict=False: {(os.major(held.st_dev), os.minor(held.st_dev), held.st_ino)}
def answer():
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        rc = r.main([root])
    return [rc, err.getvalue()]
out = {"uid": os.geteuid(), "control": answer()}
# the open (O_PATH) or the lstat of one folder, by its name in its parent, fails with an error that is not "gone" nor
# "a link"; the parent is the folder made here, known by its device and inode (a host folder of the same name above
# W is passed as it is)
real_open, real_stat = os.open, os.stat
def refusing_open(name, parent):
    k = key(parent)
    def opened(path, flags, *a, dir_fd=None, **kw):
        if path == name and dir_fd is not None and at(dir_fd, k):
            raise PermissionError(errno.EACCES, "Permission denied")
        return real_open(path, flags, *a, dir_fd=dir_fd, **kw)
    return opened
def refusing_lstat(name, parent):
    k = key(parent)
    def stat(path, *a, dir_fd=None, follow_symlinks=True, **kw):
        if path == name and dir_fd is not None and not follow_symlinks and at(dir_fd, k):
            raise PermissionError(errno.EACCES, "Permission denied")
        return real_stat(path, *a, dir_fd=dir_fd, follow_symlinks=follow_symlinks, **kw)
    return stat
os.open = refusing_open("step", W)
out["step unopened"] = answer()
os.open = real_open
os.stat = refusing_lstat("step", W)
out["step not looked at"] = answer()
os.stat = refusing_lstat("netpy", step)
out["install not looked at"] = answer()
os.stat = real_stat
print(json.dumps(out))
"""


def test_through_root_a_folder_above_the_install_it_may_not_open_cannot_check(tmp_path):
    # a folder above the install that root, having looked at it by lstat, may not open for search, and not because it
    # is gone or a link put there since: "could not be checked", named; taken for no install, the walk would not be
    # made, and the answer be "none"
    r = in_namespace(tmp_path, NS_ABOVE_UNREAD)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    assert r['control'] == [0, ''], r['control']   # the walk made, and the held file found by its device and inode
    rc, said = r['step unopened']
    assert rc == 2 and w + '/step: Permission denied' in said, r['step unopened']


def test_through_root_a_folder_above_the_install_or_the_install_it_may_not_lstat_cannot_check(tmp_path):
    # a folder above the install, or the install itself, that root may not look at by lstat, and not because it is
    # gone or not a folder: "could not be checked", named; taken for no install, the walk would not be made, and the
    # answer be "none"
    r = in_namespace(tmp_path, NS_ABOVE_UNREAD)
    w = str(tmp_path / 'ns')
    assert r['uid'] == 0
    assert r['control'] == [0, ''], r['control']   # the walk made, and the held file found by its device and inode
    rc, said = r['step not looked at']
    assert rc == 2 and w + '/step: Permission denied' in said, r['step not looked at']
    rc, said = r['install not looked at']
    assert rc == 2 and w + '/step/netpy: Permission denied' in said, r['install not looked at']


# ---- round 11: a process /proc lists whose command line root may not read

def proc_listing(monkeypatch, euid, entries):
    """A /proc that lists only the numbers in entries, each command line read as given there (bytes), or failing with
    the errno given; os.geteuid() says euid."""
    monkeypatch.setattr(os, 'geteuid', lambda: euid)
    real_listdir, real_open = os.listdir, open

    def listdir(path='.'):
        return [str(n) for n in entries] if path == '/proc' else real_listdir(path)

    def opened(path, *a, **kw):
        m = re.fullmatch(r'/proc/(\d+)/cmdline', os.fsdecode(path)) if isinstance(path, (str, bytes)) else None
        if m and int(m.group(1)) in entries:
            v = entries[int(m.group(1))]
            if isinstance(v, int):
                raise OSError(v, os.strerror(v), path)
            return io.BytesIO(v)
        return real_open(path, *a, **kw)
    monkeypatch.setattr(os, 'listdir', listdir)
    monkeypatch.setattr(running, 'open', opened, raising=False)


UNREAD, NETBEANS = 4190001, 4190002   # numbers no process of this host is likely to carry; only the stub lists them


def netbeans_of(prefix):
    return ('java\0-Dnetbeans.home=%s/platform\0org.netbeans.Main\0' % prefix).encode()


def test_through_root_a_process_whose_command_line_may_not_be_read_fails_the_check(tmp_path, monkeypatch, capsys):
    # root that lists a process and may not read its command line (hidepid=noaccess, a security module's file rule)
    # cannot tell whether it is a NetBeans: never "none", nor "running" by the others alone. Any error but "gone"
    # (EIO is neither a refusal nor gone): a rule narrowed to EPERM and EACCES does not pass
    prefix = str(tmp_path / 'netpy')
    for err in (errno.EACCES, errno.EPERM, errno.EIO):
        for others in ({}, {NETBEANS: netbeans_of(prefix)}):
            proc_listing(monkeypatch, 0, {1: b'/sbin/init\0', UNREAD: err, **others})
            assert running.main([prefix]) == 2, (err, others)
            out, said = capsys.readouterr()
            assert out == '' and '/proc/%d/cmdline: %s' % (UNREAD, os.strerror(err)) in said, (err, said)


def test_as_you_a_process_whose_command_line_may_not_be_read_is_passed_over(tmp_path, monkeypatch, capsys):
    # the control: as anyone but root, another account's process is passed over, and the answer is what it is
    # without it
    prefix = str(tmp_path / 'netpy')
    for err in (errno.EACCES, errno.EPERM, errno.EIO):
        proc_listing(monkeypatch, 1000, {1: b'/sbin/init\0', UNREAD: err})
        assert running.main([prefix]) == running.NONE, err
        proc_listing(monkeypatch, 1000, {1: b'/sbin/init\0', UNREAD: err, NETBEANS: netbeans_of(prefix)})
        assert running.main([prefix]) == 0, err
        assert capsys.readouterr().out == '%d java\n' % NETBEANS


def test_through_root_a_process_gone_before_its_command_line_is_read_is_passed_over(tmp_path, monkeypatch, capsys):
    prefix = str(tmp_path / 'netpy')
    for err in (errno.ENOENT, errno.ESRCH):
        proc_listing(monkeypatch, 0, {1: b'/sbin/init\0', UNREAD: err})
        assert running.main([prefix]) == running.NONE, err
        proc_listing(monkeypatch, 0, {1: b'/sbin/init\0', UNREAD: err, NETBEANS: netbeans_of(prefix)})
        assert running.main([prefix]) == 0, err
        out, said = capsys.readouterr()
        assert out == '%d java\n' % NETBEANS and said == '', (err, said)
