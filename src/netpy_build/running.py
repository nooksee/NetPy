#!/usr/bin/env python3
"""Is a NetBeans (NetPy) running? As a program: print each such process, exit 0 if any, 1 if none.

usage: running.py [INSTALL_DIR]

A NetBeans process is a java whose arguments hold org.netbeans.Main (or the updater), or a shell whose script
argument is NetBeans' launcher (.../platform/lib/nbexec or .../bin/netbeans). With INSTALL_DIR, only processes
of that install count (paths compared after resolving links). It reads argument positions, never command-line
text as a whole, so neither its own process nor the shell that started it can match (their arguments name this
file or another script, not NetBeans). It skips only its own process. It does not skip its ancestors: run from a
terminal inside NetPy, NetPy's own java is an ancestor and must be seen. This file has no imports from its
package: the installer runs it on its own.
"""
import os
import sys


def classify(argv, root=None):
    """'java' or the shell's name if argv is a NetBeans process (of root, when given), else None."""
    if not argv:
        return None
    prog = os.path.basename(argv[0])

    def mine(path):
        return root is None or os.path.realpath(path).startswith(os.path.realpath(root) + os.sep)

    if prog == 'java':
        if any(a in ('org.netbeans.Main', 'org.netbeans.updater.UpdaterFrame') for a in argv):
            homes = [a.split('=', 1)[1] for a in argv if a.startswith('-Dnetbeans.home=')]
            if root is None or any(mine(h) for h in homes):
                return 'java'
    elif prog in ('sh', 'bash', 'dash') and len(argv) > 1:
        script = argv[1]
        if (script.endswith('/platform/lib/nbexec') or script.endswith('/bin/netbeans')) and mine(script):
            return prog
    return None


def cmdlines(skip=()):
    """(pid, argv) for every process this user can read, but those in skip."""
    for d in os.listdir('/proc'):
        if not d.isdigit() or int(d) in skip:
            continue
        try:
            raw = open('/proc/%s/cmdline' % d, 'rb').read()
        except OSError:
            continue
        yield int(d), [a.decode('utf-8', 'replace') for a in raw.split(b'\0') if a]


def netbeans_pids(root=None):
    hits = []
    for pid, argv in cmdlines(skip=(os.getpid(),)):
        kind = classify(argv, root)
        if kind:
            hits.append((pid, kind))
    return sorted(hits)


if __name__ == '__main__':
    found = netbeans_pids(sys.argv[1] if len(sys.argv) > 1 else None)
    for pid, kind in found:
        print('%d %s' % (pid, kind))
    sys.exit(0 if found else 1)
