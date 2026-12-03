import os
import subprocess
import sys
import time
from pathlib import Path

from conftest import outside
from netpy_build import guard


def test_within():
    assert guard.within('/a/b', '/a') and guard.within('/a', '/a') and guard.within('/a/b', '/a/')
    assert not guard.within('/ab', '/a') and not guard.within('/a', '/a/b')


def test_an_ordinary_home_has_no_problem(tmp_path):
    (tmp_path / '.netpy' / '32' / 'config').mkdir(parents=True)
    (tmp_path / '.cache' / 'netpy' / '32').mkdir(parents=True)
    assert guard.install_problem('/opt/netpy', str(tmp_path)) is None
    assert guard.install_problem(str(tmp_path / '.local' / 'share' / 'netpy'), str(tmp_path)) is None
    assert guard.remove_problem('/opt/netpy', str(tmp_path), ['bin', 'netpy']) is None
    assert guard.links(str(tmp_path)) == []


def test_loops_resolve_at_once(tmp_path):
    for link, target in (('.netpy', '.netpy/32'), ('a', 'b'), ('b', 'a/x')):
        (tmp_path / link).symlink_to(target)
    (tmp_path / '.cache').mkdir()
    (tmp_path / '.cache' / 'netpy').symlink_to('netpy/32')
    t = time.monotonic()
    why = guard.install_problem(str(tmp_path / 'np'), str(tmp_path))   # a settings folder that loops cannot be used
    assert why and 'leads nowhere, or loops' in why and 'inside' not in outside(why, tmp_path)
    assert guard.remove_problem(str(tmp_path / 'np'), str(tmp_path), ['netpy']) is None
    assert sorted(os.path.basename(p) for p in guard.links(str(tmp_path))) == ['.netpy', 'netpy']
    assert time.monotonic() - t < 5


def test_a_link_to_the_root_is_named_not_searched(tmp_path):
    (tmp_path / '.netpy' / '32').mkdir(parents=True)
    (tmp_path / '.netpy' / '32' / 'everything').symlink_to('/')
    t = time.monotonic()
    assert guard.install_problem('/opt/netpy', str(tmp_path)) is None   # / is not inside /opt/netpy
    assert guard.links(str(tmp_path)) == [str(tmp_path / '.netpy' / '32' / 'everything')]
    assert time.monotonic() - t < 5


def test_a_dangling_link_into_the_prefix_is_no_problem(tmp_path):
    (tmp_path / '.netpy').mkdir()
    (tmp_path / '.netpy' / '.aicoder').symlink_to(tmp_path / 'np' / 'gone')
    assert guard.install_problem(str(tmp_path / 'np'), str(tmp_path)) is None
    assert guard.remove_problem(str(tmp_path / 'np'), str(tmp_path), ['netpy', 'gone']) is None


def test_the_prefix_being_the_settings_folder_says_so(tmp_path):
    (tmp_path / 'np').mkdir()
    (tmp_path / '.netpy').mkdir()
    (tmp_path / '.netpy' / '32').symlink_to(tmp_path / 'np')
    why = guard.install_problem(str(tmp_path / 'np'), str(tmp_path))
    assert why and "is NetPy's settings folder" in why and 'inside' not in outside(why, tmp_path)


def test_a_settings_folder_that_leads_nowhere_or_is_no_folder_is_refused(tmp_path):
    (tmp_path / '.netpy').symlink_to(tmp_path / 'unmounted' / 'userdir')
    why = guard.install_problem('/opt/netpy', str(tmp_path))
    assert why and 'leads nowhere' in why and 'mount' in why
    assert guard.remove_problem('/opt/netpy', str(tmp_path), ['netpy']) is None
    (tmp_path / '.netpy').unlink()
    (tmp_path / '.netpy').write_text('a file')
    why = guard.install_problem('/opt/netpy', str(tmp_path))
    assert why and 'is not a folder' in why


def test_a_cache_folder_that_leads_nowhere_is_refused(tmp_path):
    (tmp_path / '.cache').mkdir()
    (tmp_path / '.cache' / 'netpy').symlink_to(tmp_path / 'unmounted')
    why = guard.install_problem('/opt/netpy', str(tmp_path))
    assert why and "cache folder" in why and 'leads nowhere' in why


def test_settings_that_lead_to_the_home_or_above_are_not_searched(tmp_path):
    for target in ('..', '/'):
        home = tmp_path / ('h' + str(len(target)))
        (home / '.netpy').mkdir(parents=True)
        (home / '.netpy' / '32').symlink_to(target)
        t = time.monotonic()
        why = guard.install_problem('/opt/netpy', str(home))
        # every prefix lies inside /, which says so first
        assert why and ('is your home folder or holds it' if target == '..' else "inside NetPy's settings") in why, why
        try:
            guard.remove_problem('/opt/netpy', str(home), ['netpy'])
            assert False, 'remove_problem should not have answered'
        except guard.Unchecked as e:
            assert 'home folder' in str(e)
        assert time.monotonic() - t < 5


def test_settings_with_too_many_entries_are_not_searched_to_the_end(tmp_path, monkeypatch):
    monkeypatch.setattr(guard, 'MAX_ENTRIES', 5)
    (tmp_path / '.netpy' / '32').mkdir(parents=True)
    for i in range(10):
        (tmp_path / '.netpy' / '32' / str(i)).write_text('x')
    why = guard.install_problem('/opt/netpy', str(tmp_path))
    assert why and 'more than 5 entries' in why


def test_a_folder_in_the_settings_that_cannot_be_read_is_not_taken_as_empty(tmp_path):
    if os.geteuid() == 0:
        return
    shut = tmp_path / '.netpy' / '32' / 'shut'
    shut.mkdir(parents=True)
    shut.chmod(0)
    try:
        why = guard.install_problem('/opt/netpy', str(tmp_path))
    finally:
        shut.chmod(0o755)
    assert why and 'could not be read' in why


def test_settings_and_cache_that_overlap_are_refused(tmp_path):
    layouts = {
        'cache-into-settings': lambda h: (h / '.cache' / 'netpy').symlink_to('../.netpy'),
        'settings-into-cache': lambda h: ((h / '.cache' / 'netpy' / '32').mkdir(parents=True),
                                          (h / '.netpy' / '32').rmdir(),
                                          (h / '.netpy' / '32').symlink_to('../.cache/netpy/32')),
        'link-into-cache': lambda h: ((h / '.cache' / 'netpy' / '32' / 'x').mkdir(parents=True),
                                      (h / '.netpy' / '32' / 'config').symlink_to('../../.cache/netpy/32/x')),
    }
    for name, make in layouts.items():
        home = tmp_path / name
        (home / '.netpy' / '32').mkdir(parents=True)
        (home / '.cache').mkdir()
        make(home)
        why = guard.install_problem('/opt/netpy', str(home))
        assert why and 'cache' in why and 'Nothing was changed' in why, (name, why)


def test_the_command_says_why_it_could_not_check(tmp_path, capsys):
    (tmp_path / '.netpy').symlink_to('/')
    assert guard.main(['install', '/opt/netpy', str(tmp_path)]) == 3
    assert capsys.readouterr().out.startswith('refused: ')
    assert guard.main(['remove', '/opt/netpy', str(tmp_path), 'netpy']) == 3
    assert 'Nothing removed.' in capsys.readouterr().out
    assert guard.main(['links', str(tmp_path)]) == 4
    assert 'home folder' in capsys.readouterr().out


def test_a_cache_under_a_folder_that_leads_nowhere_loops_or_cannot_be_searched_is_refused(tmp_path):
    cases = {'nowhere': 'is a link that leads nowhere', 'loop': 'is a link that leads nowhere, or loops',
             'file': 'is not a folder', 'shut': 'cannot be searched'}
    for case, says in cases.items():
        home = tmp_path / case
        home.mkdir()
        cache = home / '.cache'
        if case == 'nowhere':
            cache.symlink_to(tmp_path / 'unmounted' / 'cache')
        elif case == 'loop':
            cache.symlink_to('.cache')
        elif case == 'file':
            cache.write_text('a file')
        else:
            (cache / 'netpy').mkdir(parents=True)
            cache.chmod(0)
        try:
            why = guard.install_problem('/opt/netpy', str(home))
        finally:
            if case == 'shut':
                cache.chmod(0o755)
        # the folder at fault is named first, then the cache folder it is on the way to
        assert why and why.startswith('refused: %s %s' % (cache, says)) and 'cache folder' in why, (case, why)


def test_a_cache_under_a_folder_that_leads_elsewhere_is_no_problem(tmp_path):
    (tmp_path / 'disk' / 'cache').mkdir(parents=True)
    (tmp_path / 'home').mkdir()
    (tmp_path / 'home' / '.cache').symlink_to(tmp_path / 'disk' / 'cache')
    assert guard.install_problem('/opt/netpy', str(tmp_path / 'home')) is None


def test_as_a_program_it_prints_a_path_that_is_not_utf8_as_it_is(tmp_path):
    (tmp_path / '.netpy' / '32').mkdir(parents=True)
    prefix = os.path.join(str(tmp_path), '.netpy', os.fsdecode(b'odd\xffname'))
    r = subprocess.run([sys.executable, '-I', str(Path(guard.__file__)), 'install', prefix, str(tmp_path)],
                       capture_output=True, env={'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'})
    assert r.returncode == 3 and b'odd\xffname' in r.stdout, r.stdout + r.stderr
    assert b'Traceback' not in outside(r.stderr, tmp_path), r.stdout + r.stderr
