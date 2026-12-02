import json

import pytest

from netpy_build import pins, __version__
from netpy_build.paths import REPO


def test_check_accepts_a_matching_file_and_refuses_a_changed_one(tmp_path):
    f = tmp_path / 'a.bin'
    f.write_bytes(b'netpy')
    pin = {'sha256': pins.digest(f), 'sha1': pins.digest(f, 'sha1')}
    pins.check(pin, f)
    f.write_bytes(b'netpy!')
    with pytest.raises(SystemExit):
        pins.check(pin, f)


def test_check_fails_closed_without_a_digest(tmp_path):
    f = tmp_path / 'a.bin'
    f.write_bytes(b'x')
    with pytest.raises(SystemExit):
        pins.check({'sha-256': 'typo'}, f)


def test_the_shipped_pins_are_complete():
    p = json.loads((REPO / 'pins.json').read_text())
    assert p['netpy']['version'] == __version__
    for key in ('netbeans', 'jdk', 'nbjavac'):
        assert any(a in p[key] for a in ('sha512', 'sha256', 'sha1')) and p[key]['url'].startswith('https://')
    for plug in p['plugins']:
        assert len(plug['commit']) == 40 and plug['repo'].startswith('https://github.com/nooksee/')
        assert plug['nbm'].startswith('target/') and plug['branch'] in ('netpy', 'stela')
