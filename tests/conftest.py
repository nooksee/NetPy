"""Shared helpers: small synthetic NetBeans archives and jars, built in memory. No test reads the network,
the real home or a real NetBeans."""
import io
import os
import subprocess
import zipfile

import pytest


def shell_quoted(text):
    """text as the scripts print it in a command to type: bash's printf %q, in the scripts' locale (none set)."""
    return subprocess.run(['bash', '-c', 'printf %q "$1"', '-', str(text)], env={'PATH': '/usr/bin:/bin'},
                          capture_output=True, text=True, errors='surrogateescape', check=True).stdout


def outside(said, folder):
    """said (str or bytes) with each spelling of folder, a test's own tmp_path, replaced by <tmp>: as given, as the
    kernel names it, and as the scripts quote it in a command to type. A check that a program does not say something
    looks at what it says outside the test's own folder, so a host folder above tmp_path whose name holds the words is
    not taken for them; the names a test made below tmp_path stay as they are."""
    forms = {str(folder), os.path.realpath(folder)}
    forms |= {shell_quoted(f) for f in forms}
    for f in sorted(forms, key=len, reverse=True):
        if isinstance(said, bytes):
            said = said.replace(os.fsencode(f), b'<tmp>')
        else:
            said = said.replace(f, '<tmp>')
    return said


def jar_bytes(manifest: dict, extra: dict = None) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as z:
        z.writestr('META-INF/MANIFEST.MF', 'Manifest-Version: 1.0\n' + ''.join('%s: %s\n' % kv for kv in manifest.items()))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return buf.getvalue()


def module_xml(jar: str, kind: str = 'regular') -> str:
    flags = {'regular': ('false', 'false'), 'autoload': ('true', 'false'), 'eager': ('false', 'true')}[kind]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<module name="x">\n'
            '    <param name="autoload">%s</param>\n    <param name="eager">%s</param>\n'
            '    <param name="enabled">true</param>\n    <param name="jar">%s</param>\n</module>\n' % (flags[0], flags[1], jar))


@pytest.fixture
def make_archive(tmp_path):
    """make_archive({path inside the zip: bytes or str}) -> the zip's path."""
    def make(entries: dict):
        p = tmp_path / 'netbeans-test.zip'
        with zipfile.ZipFile(p, 'w') as z:
            for name, data in entries.items():
                z.writestr(name, data)
        return p
    return make
