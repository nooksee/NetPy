#!/usr/bin/env python3
"""Is a NetBeans (NetPy) running? As a program: print each such process, and exit 0 if any, 10 if none, and 2 (or
anything else) if that could not be checked.

usage: running.py [INSTALL_DIR]

"None" is 10, a code Python never gives by itself. A copy of this file that is missing or no longer parses ends with
1 or 2. A copy cut short that still parses ends with 2 once its guard is set (one that has lost only its last line
feed is the whole program); cut before that, it ends with 1 where what is left stops at an error, and with 0 where it
runs to its end (an empty file is one). A caller must take 1 and 2 as "could not be checked", never as "none"; it
takes 0 as "running" and refuses. Where the check itself answers 2, the one line it writes on stderr says why; a run
that is interrupted may end with 2 and Python's own lines, and a cut copy may answer 2 and say nothing.

A NetBeans process is a java whose arguments hold org.netbeans.Main (or the updater), or a shell whose script
argument is NetBeans' launcher (.../platform/lib/nbexec or .../bin/netbeans). It reads argument positions, never
command-line text as a whole, so neither its own process nor the shell that started it can match (their arguments
name this file or another script, not NetBeans). It skips only the entry that carries its own number, which it takes
for its own process. It does not skip its ancestors: run from a terminal inside NetPy, NetPy's own java is an
ancestor and must be seen.

With INSTALL_DIR, only processes of that install count. A process is of the install when:
  - what the kernel says it runs, has open or has mapped (/proc/PID/exe, fd and maps: whole paths, every link
    already resolved by the kernel) lies inside the install; or
  - one of those files is one of the install's own files by identity (device and inode, from /proc/PID/maps, and
    from /proc/PID/fdinfo with the mount's device in /proc/PID/mountinfo): a process in another mount namespace (a
    container, toolbox or bind mount) may see the install under another name; or
  - a path in its arguments lies inside the install.
Run as root (through sudo), a path in another program's arguments is compared as written and never followed: it may
name a link of another account's, in a folder that is theirs. And a process that /proc lists and root may not read
makes the check fail, never pass: any process whose command line root may not read, and a NetBeans process that does
not name the install in its arguments and whose other /proc entries (what it runs, has open or has mapped) root may
not read (a root without CAP_SYS_PTRACE, as in a container). So does a root that may not read /proc/1/cmdline, which
is a root that does not see every process (/proc mounted with hidepid, or not mounted). A root that does read it may
still not see every process: see the known limits. Run as anyone else, a path in another program's arguments is
followed, as that account, and another account's process, whose /proc entries may not be read, is judged by its
arguments alone, or, where /proc is mounted with hidepid and hides it from that account, is not seen at all. The
check sees the processes of the /proc that is mounted where it runs, which it takes for that of its own process
space, and it skips the entry that carries its own number.

Of /proc, it reads a descriptor's fdinfo only where the descriptor's link text is a whole path (never for an
anon_inode:, pipe: or socket: one: reading an epoll's fdinfo can hold the reader as long as another account likes),
and maps and mountinfo line by line, split at the line feed only (a folder name may hold a carriage return).

The install's own files are learnt by a walk that follows nothing and opens no file: it opens the install one step
at a time from /, and each folder in it relative to its parent's descriptor, every time with O_DIRECTORY|O_NOFOLLOW,
and takes each entry's device and inode by lstat. A folder above the install is opened for search alone (O_PATH), as
a lookup by name is, so one that may be passed but not listed (mode --x) hides nothing; like a lookup by name, it
passes the folder that is at that name when it is opened, without comparing it with its lstat, so a file system
mounted there at that moment (an automount) is passed through; only the folders the walk lists are opened for
reading. A link is never opened, at the top or inside. Run as root, the check vets the install for itself: it takes
the folder as given (no link resolved), and walks it only when it is a real folder all the way from / (no link at any
step), root's, and not writable by group or others; it stops with "could not be checked" at a folder inside that is
not so, before it opens it. Where the folder is not such an install (not there, empty, another account's, or, once
opened, without the device and inode its lstat saw), root makes no walk and judges by name alone. Run as anyone else,
the folder's links are resolved (as that account) and a folder inside that cannot be read is passed over.

Known limits, stated and not closed:
  - an overlay whose layers lie on different file systems: the kernel gives the overlay's device, and an inode with
    a layer number added, so a NetPy that sees the install only through such an overlay is not seen by identity;
  - btrfs subvolumes (stat gives a device other than the one the kernel names); a file held open (not mapped) through
    a mount that was detached since (the kernel no longer names that mount); a process that holds only a folder of
    the install under another name, or whose only tie to the install is its working folder;
  - an install whose own folder, once opened, does not have the device and inode its lstat saw: one on which a file
    system is mounted only when it is opened (an automount that is not mounted when the check looks); one replaced,
    or mounted over, between the two calls; or one inside an overlay whose layers lie on different file systems,
    which the kernel may give back with another inode number once it has dropped the folder's cached entry: no walk
    is made and nothing is said, for root and for anyone, so a NetPy that sees the install only under another name
    reads as "none" (the automount measured with a stand-in mount, and the overlay with a remount that drops the
    entry, neither as it comes by itself);
  - a file really named "... (deleted)" is taken for a removed file of that name without the mark;
  - a NetBeans process that ends during root's scan, after its command line was read: where its arguments name the
    install it is still counted as running; where they do not, it is passed over once it is gone, and it gives "could
    not be checked" while it has ended and is not yet reaped (a zombie; measured as the root of a user namespace,
    reasoned for the host's own root);
  - a descriptor's fdinfo is read after its link text: a process that closes the descriptor and takes its number
    again for an epoll between the two reads can still hold the check (the window is narrowed, not closed; reasoned,
    not measured);
  - where /proc is mounted with hidepid=invisible or hidepid=ptraceable and root reads /proc/1/cmdline but has no
    power over some other process, that process is not listed for root and the check answers "none" for it; with
    hidepid=noaccess it is listed, its command line may not be read, and the check answers "could not be checked".
    Measured: in a process space without CAP_SYS_PTRACE (a container whose runtime drops it), a process that made
    itself not dumpable; processes put into a process space from outside it; and a root that a security module
    confines (a Landlock domain, an enforced AppArmor profile) with every capability bit set. Reasoned, not run: a
    process of another account. A root that holds every capability over every process of its process space, and that
    no security module confines, sees them all;
  - run as an ordinary account where /proc is mounted with hidepid and hides other accounts' processes from that
    account (its gid= option can exempt a group), another account's NetPy is not seen at all, and the check answers
    "none" for it;
  - the processes are those of the /proc mounted where the check runs: run after entering only the mount namespace of
    another process space, or in a process space that kept its parent's /proc, the check reads that other list and
    skips whatever carries its own number in it;
  - run as an ordinary account where /proc is an empty folder (a chroot in which /proc is not mounted), the check
    sees no process and answers "none"; run as root there, it answers "could not be checked".
So close NetPy before an install is replaced or removed: if the check cannot tell, the install is left as it is.

This file has no imports from its package: the installer runs it on its own.
"""
import errno
import os
import stat
import sys

if __name__ == '__main__':
    # a copy cut short where what is left still parses would end with 0, "running", having run nothing: once the
    # guard below is registered it ends with 2 unless the last line of the file has run; cut before that, it ends
    # with 0 or 1
    import atexit
    _finished = []
    atexit.register(lambda: _finished or os._exit(2))

NONE = 10
MAX_FILES = 200000   # an install holds some thousands of files; the identity check uses at most this many
MAX_DEPTH = 128      # folders inside folders; an install has a few tens
# a folder, opened without following a link, and never anything else (a fifo put in its place is not opened)
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK
# a folder above the install, only passed through and never listed: opened for search alone (O_PATH), which, as a
# lookup by name, needs no read permission on it
STEP_FLAGS = os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


class Unchecked(Exception):
    """A process's /proc entries, or the install's own files, could not be read where they had to be."""


def within(path: str, root: str) -> bool:
    """path is root or lies inside it."""
    return path == root or path.startswith(root.rstrip('/') + '/')


def _gone(e):
    """The process ended, or has no such entry (a kernel thread's or a zombie's exe), or a file or folder of the
    install was removed after its folder was listed: that read has nothing to say."""
    return e.errno in (errno.ENOENT, errno.ESRCH)


def _unchecked(e, what=None):
    return Unchecked('%s: %s' % (what or getattr(e, 'filename', None) or '?', e.strerror or e))


def _readable(fn, strict, *args):
    """fn(*args), or None where the entry is gone, or may not be read and strict is false."""
    try:
        return fn(*args)
    except OSError as e:
        if _gone(e) or not strict:
            return None
        raise _unchecked(e, getattr(e, 'filename', None) or args[0])


def _read(path):
    with open(path, 'rb') as f:
        return f.read()


def _opened(path):
    return open(path, 'rb')


def _lines(path, strict):
    """The lines of a /proc file as they come, each without its line feed, split at the line feed only (never with
    splitlines(), which also splits at a carriage return a folder name may hold); never read whole. Nothing where the
    file is gone, or may not be read and strict is false."""
    f = _readable(_opened, strict, path)
    if f is None:
        return
    with f:
        while True:
            try:
                line = f.readline()
            except OSError as e:
                if _gone(e) or not strict:
                    return
                raise _unchecked(e, path)
            if not line:
                return
            yield line[:-1] if line.endswith(b'\n') else line


def kernel_paths(pid, strict=False):
    """What the kernel says process pid runs, has open and has mapped, as whole paths it resolved itself; nothing is
    looked up here. strict: an entry that may not be read raises Unchecked; else it gives nothing (another account's
    process, for anyone but root)."""
    base = '/proc/%d' % pid
    out = [_readable(os.readlink, strict, base + '/exe')]
    for fd in _readable(os.listdir, strict, base + '/fd') or []:
        out.append(_readable(os.readlink, strict, '%s/fd/%s' % (base, fd)))
    for line in _lines(base + '/maps', strict):
        parts = line.split(None, 5)
        if len(parts) == 6 and parts[5].startswith(b'/'):
            out.append(os.fsdecode(parts[5]))
    # a file removed since it was opened is shown as "<path> (deleted)"
    return [p[:-len(' (deleted)')] if p.endswith(' (deleted)') else p for p in out if p and p.startswith('/')]


def kernel_ids(pid, strict=False):
    """(major, minor, inode) of each file process pid has mapped or open, as the kernel gives them, whatever name the
    process knows them by; nothing is looked up here. A descriptor's fdinfo is read only where its link text is a
    whole path: an anon_inode:, pipe: or socket: one is never read."""
    base = '/proc/%d' % pid
    out = set()
    for line in _lines(base + '/maps', strict):
        parts = line.split(None, 5)
        if len(parts) >= 5 and parts[4] != b'0':
            try:
                major, minor = (int(x, 16) for x in parts[3].split(b':'))
                out.add((major, minor, int(parts[4])))
            except ValueError:
                pass
    mounts = {}
    for line in _lines(base + '/mountinfo', strict):
        parts = line.split()
        if len(parts) > 2:
            try:
                mounts[parts[0]] = tuple(int(x) for x in parts[2].split(b':'))
            except ValueError:
                pass
    for fd in _readable(os.listdir, strict, base + '/fd') or []:
        link = _readable(os.readlink, strict, '%s/fd/%s' % (base, fd))
        if not link or not link.startswith('/'):
            continue
        info = _readable(_read, strict, '%s/fdinfo/%s' % (base, fd)) or b''
        fields = dict(l.split(b':', 1) for l in info.split(b'\n') if b':' in l)
        dev = mounts.get(fields.get(b'mnt_id', b'').strip())
        try:
            ino = int(fields.get(b'ino', b'').strip())
        except ValueError:
            continue
        if dev and len(dev) == 2:
            out.add((dev[0], dev[1], ino))
    return out


def _closed_to_others(st):
    """root's, and not writable by group or others."""
    return st.st_uid == 0 and not st.st_mode & 0o022


def _open_top(top, as_root):
    """A descriptor of folder top (whole and normal), opened one step at a time from / with O_DIRECTORY|O_NOFOLLOW
    relative to the step before; None where top is not such a folder: not there, a link (or not a folder) at any step,
    or, as_root, not root's or writable by group or others (looked at by lstat, before it is opened). Each folder
    above top is opened for search alone (STEP_FLAGS), which needs no read permission on it, and only top, which is
    listed, for reading; top, once opened, must have the device and inode its lstat saw, for anyone (else None); a
    folder above top is not compared with its lstat: the folder at that name when it is opened is passed through, and
    a link there is not (O_NOFOLLOW)."""
    parts = [p for p in top.split('/') if p]
    fd = os.open('/', STEP_FLAGS if parts else DIR_FLAGS)
    try:
        if not parts and as_root and not _closed_to_others(os.fstat(fd)):
            return None
        for i, name in enumerate(parts):
            last = i == len(parts) - 1
            try:
                st = os.stat(name, dir_fd=fd, follow_symlinks=False)
            except OSError as e:
                if e.errno in (errno.ENOENT, errno.ENOTDIR) or not as_root:
                    return None
                raise _unchecked(e, '/' + '/'.join(parts[:i + 1]))
            if not stat.S_ISDIR(st.st_mode):
                return None
            if last and as_root and not _closed_to_others(st):
                return None
            try:
                nfd = os.open(name, DIR_FLAGS if last else STEP_FLAGS, dir_fd=fd)
            except OSError as e:
                # ENOTDIR (or ELOOP): a link put there since the lstat; not followed
                if e.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP) or not as_root:
                    return None
                raise _unchecked(e, '/' + '/'.join(parts[:i + 1]))
            os.close(fd)
            fd = nfd
            # the device and inode its lstat saw: at top only, for anyone; a folder above top is passed by its name
            # as it is when it is opened (a link put there since is not followed: O_NOFOLLOW)
            now = os.fstat(fd)
            if last and (now.st_dev, now.st_ino) != (st.st_dev, st.st_ino):
                return None
            if last and as_root and not _closed_to_others(now):
                return None
        top_fd, fd = fd, None
        return top_fd
    finally:
        if fd is not None:
            os.close(fd)


class _Enough(Exception):
    pass


def _walk(dfd, path, as_root, out, limit, seen, depth):
    """Adds to out the identity of each plain file in the folder open as dfd, and walks each folder in it, opened
    relative to dfd with O_DIRECTORY|O_NOFOLLOW. Every entry is looked at by lstat; a link is never opened."""
    if depth > MAX_DEPTH:
        if as_root:
            raise Unchecked('%s: folders lie deeper than %d' % (path, MAX_DEPTH))
        return
    try:
        names = os.listdir(dfd)
    except OSError as e:
        if as_root and not _gone(e):
            raise _unchecked(e, path)
        return
    for name in names:
        where = path.rstrip('/') + '/' + name
        try:
            st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
        except OSError as e:
            if as_root and not _gone(e):
                raise _unchecked(e, where)
            continue
        if stat.S_ISREG(st.st_mode):
            out.add((os.major(st.st_dev), os.minor(st.st_dev), st.st_ino))
            if len(out) >= limit:
                raise _Enough()
        elif stat.S_ISDIR(st.st_mode):
            if as_root and not _closed_to_others(st):
                raise Unchecked('%s is a folder in the install that others than root may change' % where)
            key = (st.st_dev, st.st_ino)
            if key in seen:   # a folder mounted inside itself, or seen twice through mounts
                continue
            seen.add(key)
            try:
                cfd = os.open(name, DIR_FLAGS, dir_fd=dfd)
            except OSError as e:
                if as_root and not _gone(e):
                    raise _unchecked(e, where)
                continue
            try:
                now = os.fstat(cfd)
                if (now.st_dev, now.st_ino) != key:
                    if as_root:
                        raise Unchecked('%s changed while it was looked at' % where)
                    continue
                _walk(cfd, where, as_root, out, limit, seen, depth + 1)
            finally:
                os.close(cfd)
        # a link, a device, a fifo or a socket: its lstat is all that is looked at


def file_ids(top, as_root=False, limit=MAX_FILES):
    """(major, minor, inode) of each plain file in top (whole and normal), by a walk that follows no link and opens
    no file. as_root: top is walked only when it is root's and closed to others, every folder in it must be so too
    (else Unchecked), and an error is Unchecked, never passed over, but for an entry removed since its folder was
    listed."""
    out = set()
    fd = _open_top(top, as_root)
    if fd is None:   # no install there (yet), or not one root may walk: no files
        return out
    st = os.fstat(fd)
    try:
        _walk(fd, top, as_root, out, limit, {(st.st_dev, st.st_ino)}, 0)
    except _Enough:
        pass
    finally:
        os.close(fd)
    return out


class Install:
    """The install a check is about: its name (as given, made whole and normal, for root; with links resolved, for
    anyone else), and, when first needed, its files' identities."""

    def __init__(self, root, as_root=None):
        self.as_root = os.geteuid() == 0 if as_root is None else as_root
        self.path = os.path.normpath(os.path.abspath(root)) if self.as_root else os.path.realpath(root)
        self._ids = None

    def ids(self):
        if self._ids is None:
            self._ids = file_ids(self.path, self.as_root)
        return self._ids


def classify(argv, root=None, pid=None, follow=True):
    """'java' or the shell's name if argv is a NetBeans process (of root, when given; a path or an Install), else
    None. follow: whether a path in argv is followed (its links resolved) before it is compared with root; when it is
    not (root's way), a process whose /proc entries may not be read raises Unchecked."""
    if not argv:
        return None
    prog = os.path.basename(argv[0])
    if prog == 'java':
        if not any(a in ('org.netbeans.Main', 'org.netbeans.updater.UpdaterFrame') for a in argv):
            return None
        named = [a.split('=', 1)[1] for a in argv if a.startswith('-Dnetbeans.home=')]
    elif prog in ('sh', 'bash', 'dash') and len(argv) > 1:
        if not (argv[1].endswith('/platform/lib/nbexec') or argv[1].endswith('/bin/netbeans')):
            return None
        named = [argv[1]]
    else:
        return None
    if root is None:
        return prog
    inst = root if isinstance(root, Install) else Install(root)
    for path in named:
        if within(os.path.realpath(path) if follow else os.path.normpath(path), inst.path):
            return prog
    if pid is None:
        return None
    strict = not follow
    if any(within(p, inst.path) for p in kernel_paths(pid, strict)):
        return prog
    ids = kernel_ids(pid, strict)
    if ids and ids & inst.ids():
        return prog
    return None


def cmdlines(skip=()):
    """(pid, argv) for every process whose command line may be read, but those in skip. Run as root, a process that
    is listed and whose command line may not be read raises Unchecked: it is never passed over. A process that is
    gone is passed over."""
    strict = os.geteuid() == 0
    for d in os.listdir('/proc'):
        if not d.isdigit() or int(d) in skip:
            continue
        raw = _readable(_read, strict, '/proc/%s/cmdline' % d)
        if raw is None:
            continue
        yield int(d), [os.fsdecode(a) for a in raw.split(b'\0') if a]   # a path that is not UTF-8 kept as it is


def sees_every_process():
    """Run as root: raises Unchecked where /proc/1/cmdline may not be read, which is a root that does not see every
    process of its process space (/proc mounted with hidepid, and no power over the processes it hides). It raises as
    well where /proc is not mounted. Passing it does not prove that root sees every process: see the known limits."""
    try:
        _read('/proc/1/cmdline')
    except OSError as e:
        raise Unchecked('/proc/1/cmdline: %s; this root may not see every process' % (e.strerror or e))


def netbeans_pids(root=None, follow=None):
    """(pid, kind) of each NetBeans process (of root, when given). follow: whether paths in other programs' arguments
    are followed; by default not as root."""
    as_root = os.geteuid() == 0
    if follow is None:
        follow = not as_root
    if as_root:
        sees_every_process()
    inst = Install(root, as_root) if root is not None else None
    hits = []
    for pid, argv in cmdlines(skip=(os.getpid(),)):
        kind = classify(argv, inst, pid, follow)
        if kind:
            hits.append((pid, kind))
    return sorted(hits)


def main(argv) -> int:
    try:
        found = netbeans_pids(argv[0] if argv else None)
    except Exception as e:   # never "none running" for a check that did not run
        print('the processes could not be read: %s' % e, file=sys.stderr)
        return 2
    for pid, kind in found:
        print('%d %s' % (pid, kind))
    return 0 if found else NONE


if __name__ == '__main__':
    sys.exit(_finished.append(main(sys.argv[1:])) or _finished[0])
