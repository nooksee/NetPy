"""Shared helpers: small synthetic NetBeans archives and jars, built in memory. No test reads the network,
the real home or a real NetBeans."""
import io
import zipfile

import pytest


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
