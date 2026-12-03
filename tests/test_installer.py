import os
import pathlib
import shlex
import shutil
import signal
import subprocess
import sys
import time

import pytest

from conftest import outside, shell_quoted
from netpy_build.paths import REPO

SCRIPTS = [REPO / 'installer' / 'install.sh', REPO / 'installer' / 'uninstall.sh', REPO / 'build.sh']


@pytest.mark.parametrize('script', SCRIPTS, ids=lambda p: p.name)
def test_the_scripts_parse(script):
    assert subprocess.run(['bash', '-n', str(script)]).returncode == 0


def test_help_needs_no_package(tmp_path):
    for s in SCRIPTS[:2]:
        r = subprocess.run(['bash', str(s), '--help'], capture_output=True, text=True)
        assert r.returncode == 0 and '--prefix' in r.stdout and 'set -euo' not in outside(r.stdout, tmp_path)


def test_install_from_the_repository_says_where_to_run_it(tmp_path):
    r = subprocess.run(['bash', str(SCRIPTS[0])], capture_output=True, text=True,
                       env={'HOME': str(tmp_path), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'extracted release package' in r.stdout


@pytest.fixture
def fake_package(tmp_path):
    pkg = tmp_path / 'netpy-0'
    (pkg / 'app').mkdir(parents=True)
    (pkg / 'share').mkdir()
    shutil.copy2(SCRIPTS[0], pkg / 'install.sh')
    shutil.copy2(REPO / 'src' / 'netpy_build' / 'running.py', pkg / 'share' / 'nbrunning.py')
    shutil.copy2(REPO / 'src' / 'netpy_build' / 'guard.py', pkg / 'share' / 'nbguard.py')
    (pkg / 'VERSION').write_text('0\n')
    home = tmp_path / 'home'
    home.mkdir()
    return pkg, home


@pytest.mark.parametrize('prefix,why', [('~', 'home folder'), ('/', 'home folder'), ('~/..', 'home folder'),
                                        ('~/.local', 'shared folder'), ('~/.local/share', 'shared folder'),
                                        ('/usr', 'shared folder'), ('~/.netpy/x', 'settings folder')])
def test_shared_folders_and_the_home_are_refused(fake_package, prefix, why):
    pkg, home = fake_package
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', prefix], capture_output=True, text=True,
                       env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'refused' in r.stdout and why in r.stdout, r.stdout


def test_replace_refuses_a_folder_that_is_not_netpy(fake_package):
    pkg, home = fake_package
    target = home / 'stuff'
    target.mkdir()
    (target / 'keep.txt').write_text('mine')
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', str(target), '--replace'], capture_output=True,
                       text=True, env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'not a NetPy install' in r.stdout
    assert (target / 'keep.txt').read_text() == 'mine'


@pytest.mark.parametrize('name', ['net:py', 'net$py', 'net`py', 'net%py', 'net"py', 'net\\py'])
def test_folder_names_netpy_cannot_start_from_are_refused(fake_package, name):
    pkg, home = fake_package
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', str(home / name)], capture_output=True, text=True,
                       env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'cannot start from' in r.stdout, r.stdout


OLD_HOOK = {'matcher': '*', 'hooks': [{'type': 'http', 'url': 'http://127.0.0.1:43123/'}]}
MINE = {'matcher': 'Bash', 'hooks': [{'type': 'command', 'command': 'echo mine'}]}


def claude_settings(home, groups):
    import json
    d = home / '.claude'
    d.mkdir()
    f = d / 'settings.json'
    f.write_text(json.dumps({'model': 'x', 'hooks': {'PreToolUse': groups}}))
    return f


def test_a_leftover_aicoder_hook_is_refused_and_nothing_changes(fake_package, tmp_path):
    pkg, home = fake_package
    f = claude_settings(home, [OLD_HOOK, MINE])
    before = f.read_bytes()
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', str(home / 'np')], capture_output=True, text=True,
                       env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'AI Coder 1.6.8' in r.stdout and '127.0.0.1' not in outside(r.stdout, tmp_path)
    assert f.read_bytes() == before and not (home / 'np').exists()


def test_the_removal_keeps_a_copy_and_takes_only_the_old_hook(fake_package):
    import json
    pkg, home = fake_package
    f = claude_settings(home, [OLD_HOOK, MINE])
    before = f.read_bytes()
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', str(home / 'np'), '--remove-old-aicoder-hook'],
                       capture_output=True, text=True, env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert 'removed 1 old AI Coder hook' in r.stdout, r.stdout + r.stderr
    copies = list((home / '.claude').glob('settings.json.netpy-backup-*'))
    assert len(copies) == 1 and copies[0].read_bytes() == before
    d = json.loads(f.read_text())
    assert d['hooks']['PreToolUse'] == [MINE] and d['model'] == 'x'


def test_a_users_own_http_hook_is_not_taken_for_the_old_one(fake_package, tmp_path):
    pkg, home = fake_package
    f = claude_settings(home, [{'matcher': 'Bash', 'hooks': [{'type': 'http', 'url': 'http://localhost:8080/log'}]}])
    before = f.read_bytes()
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', str(home / 'np')], capture_output=True, text=True,
                       env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert 'AI Coder 1.6.8' not in outside(r.stdout, tmp_path) and f.read_bytes() == before


def fake_install(prefix, names=('bin', 'netpy', 'netpy.svg')):
    """An install as the uninstaller sees it: BUILD.txt, TOP-LEVEL.txt, nbguard.py and nbrunning.py in prefix/netpy."""
    (prefix / 'netpy').mkdir(parents=True, exist_ok=True)
    for n in names:
        if n not in ('netpy', 'netpy.svg'):
            (prefix / n).mkdir(exist_ok=True)
    (prefix / 'netpy' / 'BUILD.txt').write_text('NetPy test\n')
    (prefix / 'netpy' / 'TOP-LEVEL.txt').write_text(''.join(n + '\n' for n in names))
    shutil.copy2(REPO / 'src' / 'netpy_build' / 'guard.py', prefix / 'netpy' / 'nbguard.py')
    shutil.copy2(REPO / 'src' / 'netpy_build' / 'running.py', prefix / 'netpy' / 'nbrunning.py')
    return prefix


def run(cmd, env, timeout=60, cwd=None, pass_fds=()):
    """Run a script in a session of its own, with at most 2 GiB of memory, and stop everything in that session if it
    runs past the timeout: a script that hangs (a realpath on a link loop, say) leaves nothing running behind it.
    pass_fds: descriptors the script is handed open, at the same numbers."""
    import resource
    import signal

    def cap():
        resource.setrlimit(resource.RLIMIT_AS, (2 << 30, 2 << 30))
    # output read as the bytes it is (a name that is not UTF-8 comes back as written)
    p = subprocess.Popen([str(c) for c in cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                         errors='surrogateescape', start_new_session=True, preexec_fn=cap, cwd=cwd, pass_fds=pass_fds)
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        p.communicate()
        raise
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)   # whatever the script left running
        except ProcessLookupError:
            pass
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def uninstall(home, prefix, *extra, timeout=60):
    return run(['bash', SCRIPTS[1], '--prefix', prefix] + list(extra), {'HOME': str(home), 'PATH': '/usr/bin:/bin'},
               timeout)


def install(pkg, home, prefix, *extra, timeout=60):
    return run(['bash', pkg / 'install.sh', '--prefix', prefix] + list(extra), {'HOME': str(home), 'PATH': '/usr/bin:/bin'},
               timeout)


def test_uninstall_purge_keeps_a_copy_of_the_settings_first(tmp_path):
    import tarfile
    home = tmp_path / 'home'
    prefix = fake_install(home / '.local' / 'share' / 'netpy')
    (prefix / 'mine.txt').write_text('not NetPy')
    (home / '.netpy' / '32' / 'config').mkdir(parents=True)
    (home / '.netpy' / '32' / 'config' / 'a.xml').write_text('setting')
    r = uninstall(home, prefix, '--purge')
    assert r.returncode == 0, r.stdout + r.stderr
    kept = list(home.glob('netpy-settings-*.tar.gz'))
    assert len(kept) == 1 and '.netpy/32/config/a.xml' in tarfile.open(kept[0]).getnames()
    assert not (home / '.netpy').exists()
    assert (prefix / 'mine.txt').exists() and not (prefix / 'bin').exists()   # only NetPy's own names go


def test_a_prefix_inside_a_linked_settings_folder_is_refused(fake_package, tmp_path):
    pkg, home = fake_package
    elsewhere = tmp_path / 'disk' / 'userdir'
    elsewhere.mkdir(parents=True)
    (home / '.netpy').symlink_to(elsewhere)
    r = install(pkg, home, elsewhere / 'np')
    assert r.returncode == 2 and "inside NetPy's settings folder" in r.stdout, r.stdout
    assert not (elsewhere / 'np').exists()


def test_replace_refuses_an_install_that_holds_the_settings_folder(fake_package, tmp_path):
    pkg, home = fake_package
    prefix = fake_install(tmp_path / 'disk' / 'np')
    (prefix / 'userdir').mkdir()
    (prefix / 'userdir' / 'a.xml').write_text('setting')
    (home / '.netpy').symlink_to(prefix / 'userdir')
    r = install(pkg, home, prefix, '--replace')
    assert r.returncode == 2 and "holds NetPy's settings folder" in r.stdout, r.stdout
    assert (prefix / 'userdir' / 'a.xml').read_text() == 'setting' and not list(prefix.parent.glob('np.old-*'))


def test_a_prefix_inside_the_cache_folder_is_refused(fake_package):
    pkg, home = fake_package
    r = install(pkg, home, '~/.cache/netpy/np')
    assert r.returncode == 2 and "inside NetPy's cache folder" in r.stdout, r.stdout


@pytest.mark.parametrize('where', ['32', '.aicoder', '32/config'])
def test_replace_refuses_when_a_link_in_the_settings_leads_into_the_prefix(fake_package, tmp_path, where):
    pkg, home = fake_package
    prefix = fake_install(tmp_path / 'disk' / 'np')
    (prefix / 'kept' / 'config').mkdir(parents=True)
    (prefix / 'kept' / 'config' / 'a.xml').write_text('setting')
    (home / '.netpy' / where).parent.mkdir(parents=True, exist_ok=True)
    (home / '.netpy' / where).symlink_to(prefix / 'kept')
    r = install(pkg, home, prefix, '--replace')
    assert r.returncode == 2 and 'refused' in r.stdout and 'NetPy' in r.stdout, r.stdout
    assert (prefix / 'kept' / 'config' / 'a.xml').read_text() == 'setting'
    assert not list(prefix.parent.glob('np.old-*'))


@pytest.mark.parametrize('link,target', [('.cache/netpy', 'netpy'), ('.netpy', '.netpy'), ('.netpy', '.netpy/32'),
                                         ('.cache/netpy', 'netpy/32')])
def test_a_link_that_loops_is_refused_at_once_for_what_it_is(fake_package, tmp_path, link, target):
    pkg, home = fake_package
    (home / link).parent.mkdir(parents=True, exist_ok=True)
    (home / link).symlink_to(target)   # some realpath commands never return on the last two
    r = install(pkg, home, home / 'np', timeout=30)
    assert r.returncode == 2 and 'leads nowhere, or loops' in r.stdout, r.stdout
    said = outside(r.stdout, tmp_path)
    assert 'is inside NetPy' not in said and 'holds NetPy' not in said and 'hold a link' not in said
    assert not (home / 'np').exists()


def test_a_prefix_you_may_not_write_is_refused_naming_the_sudo_command(fake_package, tmp_path):
    pkg, home = fake_package
    shut = tmp_path / 'shut'
    shut.mkdir()
    shut.chmod(0o555)
    try:
        r = install(pkg, home, shut / 'netpy')
    finally:
        shut.chmod(0o755)
    assert r.returncode == 2 and 'sudo tar -xzf netpy-0-linux-x64.tar.gz -C /usr/local/src' in r.stdout, r.stdout
    # the folder as the installer prints it in a command to type (printf %q: a space, a quote or a * escaped)
    assert 'sudo /usr/local/src/netpy-0/install.sh --prefix %s' % shell_quoted(shut / 'netpy') in r.stdout, r.stdout
    assert not (shut / 'netpy').exists()


@pytest.mark.parametrize('where,target', [('', 'netpy/userdir'), ('.aicoder', 'netpy/aicoder')])
def test_uninstall_refuses_to_remove_an_install_that_holds_the_settings(tmp_path, where, target):
    home = tmp_path / 'home'
    home.mkdir()
    prefix = fake_install(tmp_path / 'disk' / 'np', names=('netpy',))
    (prefix / target / '32').mkdir(parents=True)
    (prefix / target / '32' / 'a.xml').write_text('setting')
    link = home / '.netpy' / where if where else home / '.netpy'
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(prefix / target)
    for extra in ([], ['--purge']):
        r = uninstall(home, prefix, *extra)
        assert r.returncode == 2 and 'Nothing removed' in r.stdout, r.stdout
        assert (prefix / target / '32' / 'a.xml').read_text() == 'setting'
        assert link.is_symlink() and (prefix / 'netpy' / 'BUILD.txt').exists()


def test_uninstall_without_nbguard_removes_nothing(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    prefix = fake_install(tmp_path / 'disk' / 'np')
    (prefix / 'netpy' / 'nbguard.py').unlink()
    r = uninstall(home, prefix)
    assert r.returncode == 2 and 'nothing removed' in r.stdout and (prefix / 'bin').exists(), r.stdout


@pytest.mark.parametrize('layout', ['settings-link', 'cache-link', 'link-inside'])
def test_uninstall_purge_leaves_settings_and_cache_that_involve_links(tmp_path, layout):
    home = tmp_path / 'home'
    prefix = fake_install(home / '.local' / 'share' / 'netpy')
    disk = tmp_path / 'disk'
    (disk / 'userdir' / '32').mkdir(parents=True)
    (disk / 'userdir' / '32' / 'a.xml').write_text('setting')
    (home / '.cache').mkdir()
    if layout == 'settings-link':
        (home / '.netpy').symlink_to(disk / 'userdir')
        (home / '.cache' / 'netpy').mkdir()
    elif layout == 'cache-link':
        (home / '.netpy' / '32').mkdir(parents=True)
        (home / '.cache' / 'netpy').symlink_to(disk / 'userdir')
    else:
        (home / '.netpy').mkdir()
        (home / '.netpy' / '32').symlink_to(disk / 'userdir' / '32')
        (home / '.cache' / 'netpy').mkdir()
    r = uninstall(home, prefix, '--purge')
    assert r.returncode == 0 and 'involve links' in r.stdout, r.stdout + r.stderr
    assert (disk / 'userdir' / '32' / 'a.xml').read_text() == 'setting'
    assert os.path.lexists(home / '.netpy') and os.path.lexists(home / '.cache' / 'netpy')
    assert not list(home.glob('netpy-settings-*')) and not prefix.exists()


def test_uninstall_finishes_on_a_settings_link_that_loops_through_itself(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    prefix = fake_install(home / '.local' / 'share' / 'netpy')
    (home / '.netpy').symlink_to('.netpy/32')   # some realpath commands never return on this
    r = uninstall(home, prefix, timeout=30)
    assert r.returncode == 0 and not prefix.exists(), r.stdout + r.stderr


def test_uninstall_of_an_install_you_may_not_remove_names_the_sudo_command(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    shut = tmp_path / 'shut'
    prefix = fake_install(shut / 'netpy')
    shut.chmod(0o555)
    try:
        r = uninstall(home, prefix)
    finally:
        shut.chmod(0o755)
    assert r.returncode == 2 and 'sudo %s' % shell_quoted('%s/netpy/uninstall.sh' % prefix) in r.stdout, r.stdout
    assert (prefix / 'bin').exists()


def test_a_prefix_through_a_loop_neither_hangs_nor_gets_past_the_guard(fake_package, tmp_path):
    pkg, home = fake_package
    (home / '.netpy').symlink_to('.netpy/32')   # some realpath commands use memory without end on this
    r = install(pkg, home, '~/.netpy/np', timeout=30)
    assert r.returncode == 2 and 'refused' in r.stdout, r.stdout + r.stderr
    r = uninstall(home, home / '.netpy' / 'np', timeout=30)
    assert r.returncode == 2 and 'does not look like a NetPy install' in r.stdout, r.stdout + r.stderr


def test_a_cache_that_leads_into_the_settings_is_refused_and_the_settings_kept(fake_package):
    pkg, home = fake_package
    (home / '.netpy' / '32' / 'config').mkdir(parents=True)
    (home / '.netpy' / '32' / 'config' / 'mine.xml').write_text('setting')
    (home / '.cache').mkdir()
    (home / '.cache' / 'netpy').symlink_to('../.netpy')
    r = install(pkg, home, home / 'np')
    assert r.returncode == 2 and 'overlap' in r.stdout, r.stdout
    assert (home / '.netpy' / '32' / 'config' / 'mine.xml').read_text() == 'setting' and not (home / 'np').exists()


def test_a_settings_link_that_leads_nowhere_is_refused_before_anything_is_copied(fake_package, tmp_path):
    pkg, home = fake_package
    (home / '.netpy').symlink_to(tmp_path / 'unmounted' / 'userdir')
    r = install(pkg, home, home / 'np')
    assert r.returncode == 2 and 'leads nowhere' in r.stdout, r.stdout
    assert not (home / 'np').exists() and not list(home.glob('np.incoming-*'))


@pytest.mark.parametrize('bad', ['..', '../victim', '*', 'a/b', '.', ' bin'])
def test_uninstall_refuses_a_name_that_is_not_plain_and_removes_nothing(tmp_path, bad):
    home = tmp_path / 'home'
    home.mkdir()
    victim = tmp_path / 'disk' / 'victim'
    victim.mkdir(parents=True)
    (victim / 'keep.txt').write_text('mine')
    prefix = fake_install(tmp_path / 'disk' / 'np')
    with open(prefix / 'netpy' / 'TOP-LEVEL.txt', 'a') as f:
        f.write(bad + '\n')
    r = uninstall(home, prefix)
    assert r.returncode == 2 and 'not a plain name' in r.stdout, r.stdout + r.stderr
    assert (victim / 'keep.txt').read_text() == 'mine' and (prefix / 'bin').exists()


@pytest.fixture
def fake_sudo(tmp_path):
    """id -u says 0, getent names a home, runuser runs the command: the scripts take the path for sudo, while every
    file stays the test account's, so root's checks must refuse."""
    fb = tmp_path / 'fakebin'
    fb.mkdir()
    home = tmp_path / 'home'
    home.mkdir(exist_ok=True)
    (fb / 'id').write_text('#!/bin/sh\n[ "$1" = -u ] && { echo 0; exit 0; }\nexec /usr/bin/id "$@"\n')
    (fb / 'getent').write_text('#!/bin/sh\necho %s\n' % shlex.quote('tester:x:1000:1000::%s:/bin/bash' % home))
    (fb / 'runuser').write_text('#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n')
    for f in fb.iterdir():
        f.chmod(0o755)
    env = {'HOME': '/root', 'PATH': '%s:/usr/bin:/bin' % fb, 'SUDO_USER': 'tester'}
    return env, home


def test_through_sudo_a_package_the_user_may_change_is_refused(fake_package, fake_sudo, tmp_path):
    pkg, _ = fake_package
    env, home = fake_sudo
    r = run(['bash', pkg / 'install.sh', '--prefix', tmp_path / 'opt' / 'netpy'], env)
    assert r.returncode == 2 and "is not root's" in r.stdout, r.stdout + r.stderr
    assert 'sudo tar -xzf netpy-0-linux-x64.tar.gz -C /usr/local/src' in r.stdout
    assert not (tmp_path / 'opt').exists()


def test_through_sudo_a_prefix_in_the_home_is_refused(fake_package, fake_sudo):
    pkg, _ = fake_package
    env, home = fake_sudo
    r = run(['bash', pkg / 'install.sh', '--prefix', home / 'np'], env)
    assert r.returncode == 2 and 'outside your home folder' in r.stdout, r.stdout + r.stderr
    assert not (home / 'np').exists()


def test_through_sudo_uninstall_runs_only_from_inside_a_root_install(fake_sudo, tmp_path):
    env, home = fake_sudo
    prefix = fake_install(tmp_path / 'opt' / 'netpy')
    # the uninstall.sh of the package, not the install's own
    r = run(['bash', SCRIPTS[1], '--prefix', prefix], env)
    assert r.returncode == 2 and 'run the uninstall.sh inside the install' in r.stdout, r.stdout + r.stderr
    # the install's own, in an install root does not own
    shutil.copy2(SCRIPTS[1], prefix / 'netpy' / 'uninstall.sh')
    r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], env)
    # the first place root's check stops at: /tmp (anyone may write there) or a folder of the test account
    assert r.returncode == 2 and 'remove only an install root owns' in r.stdout, r.stdout + r.stderr
    assert 'nothing removed' in r.stdout and (prefix / 'bin').exists()


def test_through_sudo_uninstall_refuses_an_install_in_the_home(fake_sudo):
    env, home = fake_sudo
    prefix = fake_install(home / '.local' / 'share' / 'netpy')
    shutil.copy2(SCRIPTS[1], prefix / 'netpy' / 'uninstall.sh')
    r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], env)
    assert r.returncode == 2 and 'outside your home folder' in r.stdout, r.stdout + r.stderr
    assert (prefix / 'bin').exists()


def test_a_prefix_you_may_not_write_in_your_home_names_no_sudo_command(fake_package, tmp_path):
    pkg, home = fake_package
    shut = home / 'shut'
    shut.mkdir()
    shut.chmod(0o555)
    try:
        r = install(pkg, home, shut / 'netpy')
    finally:
        shut.chmod(0o755)
    # root does not install inside a home folder, so the way out is not sudo
    assert r.returncode == 2 and 'you may not write in %s, inside your home folder' % shut in r.stdout, r.stdout
    assert 'sudo' not in outside(r.stdout, tmp_path) and not (shut / 'netpy').exists()


def test_a_prefix_you_may_not_write_names_itself_not_the_folder_above(fake_package, tmp_path):
    pkg, home = fake_package
    prefix = tmp_path / 'apps' / 'netpy'
    prefix.mkdir(parents=True)
    prefix.chmod(0o555)
    try:
        r = install(pkg, home, prefix)
    finally:
        prefix.chmod(0o755)
    assert r.returncode == 2 and 'you may not write in %s;' % prefix in r.stdout, r.stdout


def test_the_sudo_command_it_names_quotes_a_folder_with_a_space(fake_package, tmp_path):
    pkg, home = fake_package
    shut = tmp_path / 'shut down'
    shut.mkdir()
    shut.chmod(0o555)
    try:
        r = install(pkg, home, shut / 'netpy')
    finally:
        shut.chmod(0o755)
    assert r.returncode == 2 and 'install.sh --prefix %s\n' % shell_quoted(shut / 'netpy') in r.stdout, r.stdout
    assert '/shut\\ down/netpy\n' in r.stdout, r.stdout   # the space escaped, whatever the folder above holds


def test_the_sudo_command_the_uninstaller_names_quotes_a_folder_with_a_space(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    shut = tmp_path / 'shut down'
    prefix = fake_install(shut / 'netpy')
    shut.chmod(0o555)
    try:
        r = uninstall(home, prefix)
    finally:
        shut.chmod(0o755)
    assert r.returncode == 2 and 'sudo %s\n' % shell_quoted('%s/netpy/uninstall.sh' % prefix) in r.stdout, r.stdout
    # the space escaped, whatever the folder above holds
    assert '/shut\\ down/netpy/netpy/uninstall.sh\n' in r.stdout, r.stdout
    assert (prefix / 'bin').exists()


def test_nothing_in_the_folder_it_is_started_from_is_run(fake_package, tmp_path):
    pkg, home = fake_package
    (pkg / 'app' / 'netpy').mkdir()
    (pkg / 'share' / 'netpy.svg').write_text('<svg/>')
    shutil.copy2(SCRIPTS[1], pkg / 'uninstall.sh')
    (pkg / 'pythonlsp').mkdir()
    for f in ('schema.json', 'nb_test_runner.py', 'toml_handler.py'):
        (pkg / 'pythonlsp' / f).write_text('')
    start = tmp_path / 'downloads'
    start.mkdir()
    mark = tmp_path / 'PLANTED'
    # Python's -c, without -I, imports linecache from the working folder first
    for mod in ('linecache', 'encodings', 'site', 'venv'):
        (start / (mod + '.py')).write_text('open(%r, "a").write(%r)\n' % (str(mark), mod + '\n'))
    r = run(['bash', pkg / 'install.sh', '--prefix', tmp_path / 'np'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'},
            cwd=start)
    # it got as far as the Python steps (the test package holds no wheels, so the server is not made)
    assert 'installed 0 in' in r.stdout and 'Python language server was not made' in r.stdout, r.stdout + r.stderr
    assert not mark.exists(), mark.read_text()


def test_every_python_the_scripts_run_is_isolated():
    """-I keeps the working folder, the user's site and PYTHON* variables out of every Python the scripts start;
    only `-V`, which imports nothing, and pip run from its wheel (its own path first) go without it."""
    import re
    for script in SCRIPTS[:2]:
        for n, line in enumerate(script.read_text().splitlines(), 1):
            code = line.split('#', 1)[0] if not line.lstrip().startswith(('say', 'WHY=')) else ''
            for m in re.finditer(r'("\$PY"|/bin/python")\s+(\S+)', code):
                assert m.group(2) in ('-I', '-V', '"${PIPWHL[0]}/pip"'), '%s:%d: %s' % (script.name, n, line)


def test_uninstall_of_an_install_in_your_home_you_may_not_remove_names_no_sudo_command(tmp_path):
    home = tmp_path / 'home'
    shut = home / 'apps'
    prefix = fake_install(shut / 'netpy')
    shut.chmod(0o555)
    try:
        r = uninstall(home, prefix)
    finally:
        shut.chmod(0o755)
    assert r.returncode == 2 and 'you may not remove %s' % prefix in r.stdout, r.stdout
    assert 'sudo' not in outside(r.stdout, tmp_path) and (prefix / 'bin').exists()


def test_through_sudo_a_link_the_user_left_does_not_decide_where_root_installs(fake_package, fake_sudo, tmp_path):
    """Without --prefix, or with one in the home or relative to it, root installs nowhere, even where the user has
    made the name a link out of the home folder: the prefix is judged as named, before any link is followed."""
    pkg, _ = fake_package
    env, home = fake_sudo
    elsewhere = tmp_path / 'opt'
    elsewhere.mkdir()
    (home / '.local' / 'share').mkdir(parents=True)
    (home / '.local' / 'share' / 'netpy').symlink_to(elsewhere / 'a')
    (home / 'np').symlink_to(elsewhere / 'b')
    for args, cwd in (([], None), (['--prefix', home / 'np'], None), (['--prefix', 'np'], home)):
        r = run(['bash', pkg / 'install.sh'] + args, env, cwd=cwd)
        assert r.returncode == 2 and 'install outside your home folder' in r.stdout, (args, r.stdout + r.stderr)
    assert not list(elsewhere.iterdir())


def test_the_default_folder_you_may_not_write_in_is_not_offered_as_the_way_out(fake_package, tmp_path):
    pkg, home = fake_package
    share = home / '.local' / 'share'
    share.mkdir(parents=True)
    share.chmod(0o555)
    try:
        r = run(['bash', pkg / 'install.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    finally:
        share.chmod(0o755)
    assert r.returncode == 2 and 'you may not write in %s, inside your home folder' % share in r.stdout, r.stdout
    said = outside(r.stdout, tmp_path)
    assert 'such as ~/.local/share/netpy' not in said and 'sudo' not in said


def test_through_sudo_the_folder_sudo_was_typed_in_is_taken_from_the_kernel(fake_package, fake_sudo, tmp_path):
    """The operator stands in ~/Downloads, entered through a link outside the home; once the installer has started
    (here, when it asks getent for the home), the user points that link elsewhere. A relative --prefix must still
    be taken from where the operator stands, in the home, and refused; not from the link as it now leads."""
    pkg, _ = fake_package
    env, home = fake_sudo
    downloads = home / 'Downloads'
    downloads.mkdir()
    other = tmp_path / 'other'
    other.mkdir()
    door = tmp_path / 'door'
    door.symlink_to(downloads)
    fb = pathlib.Path(env['PATH'].split(':')[0])
    (fb / 'getent').write_text('#!/bin/sh\nln -sfn %s %s\necho %s\n'
                               % (shlex.quote(str(other)), shlex.quote(str(door)),
                                  shlex.quote('tester:x:1000:1000::%s:/bin/bash' % home)))
    r = run(['bash', pkg / 'install.sh', '--prefix', 'np'], dict(env, PWD=str(door)), cwd=door)
    assert os.readlink(door) == str(other)   # the swap happened
    assert r.returncode == 2 and 'install outside your home folder' in r.stdout, r.stdout + r.stderr
    assert not (other / 'np').exists()


def _swap_at_start(tmp_path, link, to):
    """A BASH_ENV file, read by the script's bash as it starts: here it stands for someone pointing link elsewhere
    just after the script has started. bash expands BASH_ENV's value before it opens the file (a $( or a backtick in
    a folder above tmp_path would be run), so the file is handed to the script open, and BASH_ENV names its
    descriptor, /dev/fd/N, which holds nothing to expand. Returns the descriptor, to pass and then close, and the
    value for BASH_ENV."""
    f = tmp_path / 'swap.sh'
    f.write_text('ln -sfn %s %s\n' % (shlex.quote(str(to)), shlex.quote(str(link))))
    fd = os.open(f, os.O_RDONLY | os.O_CLOEXEC)
    return fd, '/dev/fd/%d' % fd


def test_the_package_folder_is_taken_from_the_kernel_not_from_a_link_changed_since(fake_package, fake_sudo, tmp_path):
    pkg, _ = fake_package
    env, home = fake_sudo
    other = tmp_path / 'netpy-9'
    shutil.copytree(pkg, other)
    (other / 'VERSION').write_text('9\n')
    door = tmp_path / 'door'
    door.symlink_to(pkg)
    fd, swap = _swap_at_start(tmp_path, door, other)
    try:
        r = run(['bash', './install.sh', '--prefix', tmp_path / 'opt' / 'netpy'],
                dict(env, PWD=str(door), BASH_ENV=swap), cwd=door, pass_fds=(fd,))
    finally:
        os.close(fd)
    assert os.readlink(door) == str(other)   # the swap happened
    # the package refused is the one the operator stood in (it is not root's): netpy-0, not netpy-9
    assert r.returncode == 2 and 'netpy-0-linux-x64.tar.gz' in r.stdout, r.stdout
    assert 'netpy-9' not in outside(r.stdout, tmp_path), r.stdout


def test_uninstall_removes_the_install_it_was_started_in_not_one_a_link_leads_to_since(tmp_path):
    home = tmp_path / 'home'
    home.mkdir()
    a = fake_install(tmp_path / 'disk' / 'a')
    b = fake_install(tmp_path / 'disk' / 'b')
    for prefix in (a, b):
        shutil.copy2(SCRIPTS[1], prefix / 'netpy' / 'uninstall.sh')
    door = tmp_path / 'door'
    door.symlink_to(a / 'netpy')
    fd, swap = _swap_at_start(tmp_path, door, b / 'netpy')
    try:
        r = run(['bash', './uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'PWD': str(door),
                                             'BASH_ENV': swap}, cwd=door, pass_fds=(fd,))
    finally:
        os.close(fd)
    assert os.readlink(door) == str(b / 'netpy')
    assert r.returncode == 0 and not a.exists() and (b / 'bin').exists(), r.stdout + r.stderr


def test_started_by_its_whole_path_from_a_folder_since_removed_it_still_finds_its_package(fake_package, tmp_path):
    pkg, home = fake_package
    gone = tmp_path / 'gone'
    gone.mkdir()
    # the shell stands in a folder removed after it went there; the run gets as far as the check of the target
    r = run(['bash', '-c', 'cd "$1" && rmdir "$1" && exec bash "$2" --prefix "~"', '-', str(gone), str(pkg / 'install.sh')],
            {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'refused' in r.stdout and 'home folder' in r.stdout, r.stdout + r.stderr


def test_started_by_a_relative_path_from_a_folder_since_removed_it_says_so(fake_package, tmp_path):
    pkg, home = fake_package
    gone = tmp_path / 'gone'
    shutil.copytree(pkg, gone)
    # the package folder is removed once the script runs: here by the first test the script makes, through a
    # function the shell is handed (BASH_ENV would be read before the script is opened); the path quoted, so that a
    # folder above tmp_path whose name holds a space is not split into other folders to remove
    r = run(['bash', './install.sh', '--prefix', '/nowhere/netpy'],
            {'HOME': str(home), 'PATH': '/usr/bin:/bin',
             'BASH_FUNC_[%%': '() { rm -rf %s; builtin [ "$@"; }' % shlex.quote(str(gone))},
            cwd=gone)
    assert not gone.exists()
    assert r.returncode == 2 and 'the folder install.sh is in could not be found' in r.stdout, r.stdout + r.stderr
    assert 'Traceback' not in outside(r.stdout + r.stderr, tmp_path)


def test_a_package_under_a_folder_name_that_is_not_utf8_is_found(fake_package, tmp_path):
    pkg, home = fake_package
    odd = tmp_path / os.fsdecode(b'odd\xffname')
    odd.mkdir()
    moved = odd / 'netpy-0'
    shutil.copytree(pkg, moved)
    for how in (['bash', str(moved / 'install.sh')], ['bash', './install.sh']):
        # in a UTF-8 locale Python will not print such a name as text; the scripts take it as bytes
        r = run(how + ['--prefix', '~'], {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'},
                cwd=moved)
        assert r.returncode == 2 and 'refused' in r.stdout and 'home folder' in r.stdout, r.stdout + r.stderr


@pytest.fixture
def full_package(tmp_path):
    """A small package the installer can install whole, as yourself: no Java, no wheels (the Python server is left
    for the plugin)."""
    pkg = tmp_path / 'full' / 'netpy-0'
    (pkg / 'app' / 'bin').mkdir(parents=True)
    (pkg / 'app' / 'netpy').mkdir()
    (pkg / 'app' / 'bin' / 'netbeans').write_text('#!/bin/sh\necho netbeans\n')
    (pkg / 'app' / 'bin' / 'netbeans').chmod(0o755)
    (pkg / 'app' / 'netpy' / 'BUILD.txt').write_text('NetPy 0 test\n')
    (pkg / 'app' / 'netpy' / 'TOP-LEVEL.txt').write_text('bin\nnetpy\nnetpy.svg\n')
    (pkg / 'share').mkdir()
    shutil.copy2(SCRIPTS[0], pkg / 'install.sh')
    shutil.copy2(SCRIPTS[1], pkg / 'uninstall.sh')
    shutil.copy2(REPO / 'installer' / 'netpy.svg', pkg / 'share' / 'netpy.svg')
    shutil.copy2(REPO / 'src' / 'netpy_build' / 'running.py', pkg / 'share' / 'nbrunning.py')
    shutil.copy2(REPO / 'src' / 'netpy_build' / 'guard.py', pkg / 'share' / 'nbguard.py')
    shutil.copytree(REPO / 'defaults', pkg / 'defaults')
    (pkg / 'pythonlsp').mkdir()
    for f in ('schema.json', 'nb_test_runner.py', 'toml_handler.py'):
        (pkg / 'pythonlsp' / f).write_text('{}\n')
    (pkg / 'VERSION').write_text('0\n')
    home = tmp_path / 'home'
    home.mkdir(exist_ok=True)
    return pkg, home


def test_an_empty_launcher_entry_a_stopped_write_left_is_written_over(full_package, tmp_path):
    pkg, home = full_package
    apps = home / '.local' / 'share' / 'applications'
    apps.mkdir(parents=True)
    (apps / 'netpy.desktop').write_text('')
    prefix = tmp_path / 'inst' / 'netpy'
    r = install(pkg, home, prefix)
    assert r.returncode == 0, r.stdout + r.stderr
    text = (apps / 'netpy.desktop').read_text()
    assert 'X-NetPy=true' in text and 'X-NetPy-Prefix=%s' % prefix in text, text


def test_a_launcher_entry_that_is_not_netpys_is_left(full_package, tmp_path):
    pkg, home = full_package
    apps = home / '.local' / 'share' / 'applications'
    apps.mkdir(parents=True)
    (apps / 'netpy.desktop').write_text('[Desktop Entry]\nName=Mine\n')
    r = install(pkg, home, tmp_path / 'inst' / 'netpy')
    assert r.returncode == 0 and 'not NetPy' in r.stdout, r.stdout + r.stderr
    assert (apps / 'netpy.desktop').read_text() == '[Desktop Entry]\nName=Mine\n'


@pytest.mark.parametrize('relative', [False, True])
def test_a_prefix_whose_name_is_not_utf8_is_refused_before_anything_is_made(full_package, tmp_path, relative):
    pkg, home = full_package
    odd = tmp_path / os.fsdecode(b'odd\xffname')
    odd.mkdir()
    apps = home / '.local' / 'share' / 'applications'
    apps.mkdir(parents=True)
    (apps / 'netpy.desktop').write_text('[Desktop Entry]\nX-NetPy=true\n')
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'}
    if relative:
        r = run(['bash', pkg / 'install.sh', '--prefix', 'netpy'], env, cwd=odd)
    else:
        r = run(['bash', pkg / 'install.sh', '--prefix', odd / 'netpy'], env)
    assert r.returncode == 2 and 'not UTF-8' in r.stdout, r.stdout + r.stderr
    assert 'Traceback' not in outside(r.stdout + r.stderr, tmp_path)
    assert not (odd / 'netpy').exists() and not (home / '.local' / 'bin' / 'netpy').exists()
    assert (apps / 'netpy.desktop').read_text() == '[Desktop Entry]\nX-NetPy=true\n'


def test_through_sudo_uninstall_looks_up_nothing_in_the_home(fake_sudo, tmp_path):
    env, home = fake_sudo
    # an install the user's links lead to, which the messages must not reveal
    hidden = fake_install(tmp_path / 'secret-place' / 'np')
    (home / '.local' / 'share').mkdir(parents=True)
    (home / '.local' / 'share' / 'netpy').symlink_to(hidden)
    (home / 'probe').symlink_to(hidden)
    # the package's own uninstall.sh: not inside an install, so refused before any look at ~/.local/share/netpy
    r = run(['bash', SCRIPTS[1]], env)
    assert r.returncode == 2 and 'run the uninstall.sh inside the install' in r.stdout, r.stdout + r.stderr
    assert 'secret-place' not in outside(r.stdout + r.stderr, tmp_path)
    # an install's own uninstall.sh, with a --prefix through the user's link: compared as written, not followed
    inst = fake_install(tmp_path / 'opt' / 'netpy')
    shutil.copy2(SCRIPTS[1], inst / 'netpy' / 'uninstall.sh')
    for prefix in (home / 'probe', '~/probe'):
        r = run(['bash', inst / 'netpy' / 'uninstall.sh', '--prefix', prefix], env)
        assert r.returncode == 2 and 'removes only the install it is in, %s' % inst in r.stdout, r.stdout + r.stderr
        assert 'secret-place' not in outside(r.stdout + r.stderr, tmp_path)
    # a link of the user's to the install itself: followed, it would name the install; compared as written, it does not
    (home / 'door').symlink_to(inst)
    for prefix, cwd in ((home / 'door', None), ('door', home)):
        r = run(['bash', inst / 'netpy' / 'uninstall.sh', '--prefix', prefix], env, cwd=cwd)
        assert r.returncode == 2 and 'removes only the install it is in, %s' % inst in r.stdout, r.stdout + r.stderr
    assert (hidden / 'bin').exists() and (inst / 'bin').exists()


@pytest.mark.parametrize('how', ['whole', 'relative', 'none', 'trailing slash', 'two slashes', 'relative from /'])
def test_through_sudo_uninstall_takes_a_prefix_that_names_its_own_install(fake_sudo, tmp_path, how):
    env, home = fake_sudo
    inst = fake_install(tmp_path / 'opt' / 'netpy')
    shutil.copy2(SCRIPTS[1], inst / 'netpy' / 'uninstall.sh')
    extra = {'whole': ['--prefix', str(inst)], 'relative': ['--prefix', '..'], 'none': [],
             'trailing slash': ['--prefix', str(inst) + '/'], 'two slashes': ['--prefix', '/' + str(inst)],
             'relative from /': ['--prefix', str(inst).lstrip('/')]}[how]
    cwd = '/' if how == 'relative from /' else inst / 'netpy'
    r = run(['bash', inst / 'netpy' / 'uninstall.sh'] + extra, env, cwd=cwd)
    # it gets as far as root's own check, which the test account's files fail
    assert r.returncode == 2 and 'remove only an install root owns' in r.stdout, r.stdout + r.stderr
    assert (inst / 'bin').exists()


def test_through_sudo_a_prefix_in_the_home_spelled_with_two_slashes_is_refused_as_named(fake_package, fake_sudo):
    pkg, _ = fake_package
    env, home = fake_sudo
    r = run(['bash', pkg / 'install.sh', '--prefix', '/' + str(home / 'np')], env)
    assert r.returncode == 2 and 'outside your home folder' in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize('entry', ['empty, not yours to write', 'a link to an empty file', 'a link to nowhere'])
def test_a_launcher_entry_that_cannot_be_written_is_left_and_the_install_ends_well(full_package, tmp_path, entry):
    pkg, home = full_package
    apps = home / '.local' / 'share' / 'applications'
    apps.mkdir(parents=True)
    d = apps / 'netpy.desktop'
    elsewhere = tmp_path / 'elsewhere'
    elsewhere.mkdir()
    if entry == 'empty, not yours to write':
        d.write_text('')
        d.chmod(0o444)
    elif entry == 'a link to an empty file':
        (elsewhere / 'empty').write_text('')
        d.symlink_to(elsewhere / 'empty')
    else:
        d.symlink_to(elsewhere / 'made')
    prefix = tmp_path / 'inst' / 'netpy'
    try:
        r = install(pkg, home, prefix)
    finally:
        if not d.is_symlink():
            d.chmod(0o644)
    assert r.returncode == 0 and 'done:' in r.stdout, r.stdout + r.stderr
    assert 'Traceback' not in outside(r.stdout + r.stderr, tmp_path), r.stdout + r.stderr
    assert 'left %s as it is' % d in r.stdout
    assert (prefix / 'netpy' / 'INSTALL.txt').exists()
    assert sorted(p.name for p in elsewhere.iterdir()) == (['empty'] if entry == 'a link to an empty file' else [])
    if entry == 'a link to an empty file':
        assert (elsewhere / 'empty').read_text() == ''


def test_the_running_check_that_cannot_run_stops_the_install(full_package, tmp_path):
    pkg, home = full_package
    (pkg / 'share' / 'nbrunning.py').write_text('import sys\nsys.exit(5)\n')
    r = install(pkg, home, tmp_path / 'inst' / 'netpy')
    assert r.returncode == 2 and 'could not be checked' in r.stdout, r.stdout + r.stderr
    assert not (tmp_path / 'inst').exists()


def test_a_netpy_running_from_the_install_stops_uninstall_and_replace(full_package, tmp_path):
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    p = started_netpy(prefix / 'bin' / 'netbeans')
    try:
        r = install(pkg, home, prefix, '--replace')
        assert r.returncode == 3 and 'running from %s' % prefix in r.stdout, r.stdout + r.stderr
        r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
        assert r.returncode == 3 and 'running from %s' % prefix in r.stdout, r.stdout + r.stderr
    finally:
        os.killpg(p.pid, signal.SIGKILL)   # the shell and its sleep
        p.wait()
    r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 0 and not prefix.exists(), r.stdout + r.stderr


def test_uninstall_whose_running_check_cannot_run_removes_nothing(full_package, tmp_path):
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'netpy' / 'nbrunning.py').write_text('import sys\nsys.exit(5)\n')
    r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'could not be checked' in r.stdout, r.stdout + r.stderr
    assert (prefix / 'bin').exists() and (prefix / 'netpy' / 'BUILD.txt').exists()


def test_a_netpy_started_through_a_name_that_is_not_utf8_stops_uninstall(full_package, tmp_path):
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    door = tmp_path / os.fsdecode(b'door\xff')
    door.symlink_to(prefix)
    p = started_netpy(door / 'bin' / 'netbeans')
    try:
        r = run(['bash', prefix / 'netpy' / 'uninstall.sh'],
                {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'LANG': 'en_US.UTF-8'})
        assert r.returncode == 3 and 'running from %s' % prefix in r.stdout, r.stdout + r.stderr
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()
    assert (prefix / 'bin').exists()


def entry_writer():
    """The writer of the launcher entry, as install.sh holds it (its code, handed to Python on stdin)."""
    text = (REPO / 'installer' / 'install.sh').read_text()
    start = text.index('asuser "$PY" -I - "$PREFIX" "$D" <<\'EOF\'\n')
    body = text[text.index('\n', start) + 1:]
    return body[:body.index('\nEOF\n') + 1]


@pytest.mark.parametrize('before', ['absent', 'empty'])
def test_an_entry_that_cannot_be_written_is_said_as_it_is_left(tmp_path, before):
    # a write that fails halfway (a full disk; here a file size limit of 0): an entry the writer made is taken away,
    # and NetPy's own empty one is said to be left empty, never "as it is"
    import resource
    out = tmp_path / 'netpy.desktop'
    if before == 'empty':
        out.write_text('')

    def no_room():
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, resource.RLIM_INFINITY))
    r = subprocess.run([sys.executable, '-I', '-', '/opt/netpy', str(out)], input=entry_writer(), text=True,
                       capture_output=True, preexec_fn=no_room)
    assert r.returncode == 0 and 'Traceback' not in outside(r.stderr, tmp_path), r.stdout + r.stderr
    if before == 'absent':
        assert not out.exists() and 'made no %s' % out in r.stdout, r.stdout
    else:
        assert out.read_text() == '' and 'left %s empty' % out in r.stdout, r.stdout


def test_the_entry_writer_writes_the_entry(tmp_path):
    out = tmp_path / 'netpy.desktop'
    r = subprocess.run([sys.executable, '-I', '-', '/opt/net"py', str(out)], input=entry_writer(), text=True,
                       capture_output=True)
    assert r.returncode == 0 and r.stdout == '', r.stdout + r.stderr
    assert 'X-NetPy-Prefix=/opt/net"py\n' in out.read_text()


def test_the_running_check_runs_as_root_not_through_runuser():
    # through sudo, the check must run as root: run as the user, it cannot see another account's NetPy started
    # through a link in a home that user may not reach (round 8's fault)
    for script in SCRIPTS[:2]:
        lines = [l for l in script.read_text().splitlines()
                 if ('nbrunning.py' in l or '"$RUNNING"' in l) and '"$PY"' in l and not l.lstrip().startswith('#')]
        assert lines, script.name
        for l in lines:
            assert 'asuser' not in l and 'runuser' not in l and '"$PY" -I -' not in l, (script.name, l)


def started_netpy(path):
    """bash running path (a NetPy launcher) in a session of its own, once it holds the script open."""
    p = subprocess.Popen(['bash', str(path)], start_new_session=True)
    end = time.monotonic() + 20
    while not os.path.exists('/proc/%d/fd/255' % p.pid):
        assert p.poll() is None and time.monotonic() < end, 'the launcher did not start'
        time.sleep(0.02)
    return p


def stopped(p):
    os.killpg(p.pid, signal.SIGKILL)   # the shell and its sleep
    p.wait()


@pytest.mark.parametrize('damage', ['cut short', 'not there'])
def test_uninstall_whose_running_check_is_damaged_removes_nothing(full_package, tmp_path, damage):
    # Python ends a script that does not parse with 1, which round 9 read as "none running"; a missing check was
    # skipped
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    check = prefix / 'netpy' / 'nbrunning.py'
    if damage == 'cut short':
        text = check.read_text()
        check.write_text(text[:len(text) // 2])
    else:
        check.unlink()
    p = started_netpy(prefix / 'bin' / 'netbeans')
    try:
        r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
        why = 'nbrunning.py is missing' if damage == 'not there' else 'could not be checked'
        assert r.returncode == 2 and why in r.stdout and 'nothing removed' in r.stdout, r.stdout + r.stderr
        assert (prefix / 'bin' / 'netbeans').exists()
    finally:
        stopped(p)


def test_an_install_whose_running_check_is_cut_short_changes_nothing(full_package, tmp_path):
    pkg, home = full_package
    text = (pkg / 'share' / 'nbrunning.py').read_text()
    (pkg / 'share' / 'nbrunning.py').write_text(text[:len(text) // 2])
    r = install(pkg, home, tmp_path / 'inst' / 'netpy')
    assert r.returncode == 2 and 'could not be checked' in r.stdout, r.stdout + r.stderr
    assert not (tmp_path / 'inst').exists()


def test_a_netpy_started_while_replace_copies_the_app_stops_the_replace(full_package, tmp_path):
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    (prefix / 'netpy' / 'BUILD.txt').write_text('the earlier NetPy\n')
    # a cp that, as it copies the package's app, starts the earlier NetPy: it then runs from the install while the
    # new app is copied, as a NetPy started during a long copy does
    fake = tmp_path / 'fakebin'
    fake.mkdir()
    pidf = tmp_path / 'started.pid'
    (fake / 'cp').write_text('#!/bin/bash\n'
                             'for a; do\n'
                             '  if [ "$a" = %s ] && [ ! -e %s ]; then\n'
                             '    setsid bash %s > /dev/null 2>&1 < /dev/null & echo $! > %s\n'
                             '    for i in $(seq 500); do [ -e /proc/$!/fd/255 ] && break; sleep 0.02; done\n'
                             '  fi\n'
                             'done\n'
                             'exec /usr/bin/cp "$@"\n'
                             % tuple(shlex.quote(str(p)) for p in (pkg / 'app', pidf, prefix / 'bin' / 'netbeans',
                                                                    pidf)))
    (fake / 'cp').chmod(0o755)
    try:
        r = run(['bash', pkg / 'install.sh', '--prefix', prefix, '--replace'],
                {'HOME': str(home), 'PATH': '%s:/usr/bin:/bin' % fake})
        assert pidf.exists(), 'the NetPy was never started, so this tests nothing'
        assert r.returncode == 3 and 'running from %s' % prefix in r.stdout, r.stdout + r.stderr
        assert (prefix / 'netpy' / 'BUILD.txt').read_text() == 'the earlier NetPy\n'
        assert sorted(p.name for p in prefix.parent.iterdir()) == ['netpy'], list(prefix.parent.iterdir())
    finally:
        if pidf.exists():
            try:
                os.killpg(int(pidf.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass


def test_a_tool_that_cannot_be_copied_leaves_the_earlier_install_whole(full_package, tmp_path):
    # the install's own tools go in with the app, before the earlier NetPy is moved aside
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'netpy' / 'BUILD.txt').write_text('the earlier NetPy\n')
    (pkg / 'uninstall.sh').chmod(0o000)
    try:
        r = install(pkg, home, prefix, '--replace')
    finally:
        (pkg / 'uninstall.sh').chmod(0o755)
    assert r.returncode != 0 and 'earlier state is back' in r.stdout, r.stdout + r.stderr
    assert (prefix / 'netpy' / 'BUILD.txt').read_text() == 'the earlier NetPy\n'
    assert (prefix / 'netpy' / 'uninstall.sh').exists() and (prefix / 'netpy' / 'nbrunning.py').exists()
    assert sorted(p.name for p in prefix.parent.iterdir()) == ['netpy'], list(prefix.parent.iterdir())


@pytest.mark.parametrize('answer', [1, 2])
def test_the_cache_is_emptied_only_when_none_is_running(full_package, tmp_path, answer):
    # "none" is 10; any other answer of the check without an install named leaves the cache as it is
    pkg, home = full_package
    (pkg / 'share' / 'nbrunning.py').write_text('import sys\nsys.exit(10 if len(sys.argv) > 1 else %d)\n' % answer)
    cache = home / '.cache' / 'netpy' / '32'
    cache.mkdir(parents=True)
    (cache / 'marker').write_text('kept')
    r = install(pkg, home, tmp_path / 'inst' / 'netpy')
    assert r.returncode == 0 and "left NetPy's cache as it is" in r.stdout, r.stdout + r.stderr
    assert (cache / 'marker').read_text() == 'kept'


def test_the_cache_is_emptied_when_none_is_running(full_package, tmp_path):
    # a check that answers "none": the host's own processes (a NetBeans of the developer's) do not count here
    pkg, home = full_package
    (pkg / 'share' / 'nbrunning.py').write_text('import sys\nsys.exit(10)\n')
    cache = home / '.cache' / 'netpy' / '32'
    cache.mkdir(parents=True)
    (cache / 'marker').write_text('old')
    r = install(pkg, home, tmp_path / 'inst' / 'netpy')
    assert r.returncode == 0 and "emptied NetPy's cache" in r.stdout, r.stdout + r.stderr
    assert not cache.exists()



# ---- round 11: the prefix classified before any check; the check asked for every prefix; its reason shown

def recording_check(pkg, tmp_path, answers, said=''):
    """nbrunning.py made a stub that writes each call's arguments to a file and answers, call by call with an install
    named, from answers (the last one after that); 10 without one. With said, it writes that line on stderr each
    time. Returns the file."""
    calls = tmp_path / 'check-calls'
    (pkg / 'share' / 'nbrunning.py').write_text(
        'import sys\n'
        'f = open(%r, "a")\n'
        'f.write(repr(sys.argv[1:]) + "\\n")\n'
        'f.close()\n'
        'n = sum(1 for l in open(%r) if l != "[]\\n")\n'
        'answers = %r\n'
        'sys.stderr.write(%r)\n'
        'sys.exit(answers[min(n, len(answers)) - 1] if len(sys.argv) > 1 else 10)\n'
        % (str(calls), str(calls), answers, said + '\n' if said else ''))
    return calls


@pytest.mark.parametrize('layout', ['holds a file', 'netpy is a link', 'BUILD.txt is a link'])
def test_a_folder_that_is_not_netpy_is_refused_before_any_check_and_the_hook_step(full_package, tmp_path, layout):
    # round 10 asked first whether NetPy runs from it, as root through sudo too, and walked it to answer
    pkg, home = full_package
    calls = recording_check(pkg, tmp_path, [0])   # were it asked, it would say a NetPy runs from there
    prefix = tmp_path / 'stuff'
    prefix.mkdir()
    elsewhere = tmp_path / 'elsewhere' / 'netpy'
    elsewhere.mkdir(parents=True)
    (elsewhere / 'BUILD.txt').write_text('NetPy elsewhere\n')
    if layout == 'holds a file':
        (prefix / 'keep.txt').write_text('mine')
    elif layout == 'netpy is a link':
        (prefix / 'netpy').symlink_to(elsewhere)
    else:
        (prefix / 'netpy').mkdir()
        (prefix / 'netpy' / 'BUILD.txt').symlink_to(elsewhere / 'BUILD.txt')
    settings = claude_settings(home, [OLD_HOOK])
    before = settings.read_bytes()
    r = install(pkg, home, prefix, '--replace', '--remove-old-aicoder-hook')
    assert r.returncode == 2 and 'not a NetPy install' in r.stdout, r.stdout + r.stderr
    assert not calls.exists(), 'the check was asked: %s' % calls.read_text()
    assert settings.read_bytes() == before and not list((home / '.claude').glob('settings.json.netpy-backup-*'))
    assert sorted(p.name for p in tmp_path.iterdir() if p.name.startswith('stuff')) == ['stuff']
    assert (elsewhere / 'BUILD.txt').read_text() == 'NetPy elsewhere\n'


def classpy():
    """The prefix's classification, as install.sh holds it."""
    text = (REPO / 'installer' / 'install.sh').read_text()
    start = text.index("CLASSPY=$(cat <<'PYEOF'\n")
    body = text[text.index('\n', start) + 1:]
    return body[:body.index('\nPYEOF\n') + 1]


def test_through_sudo_an_earlier_install_is_one_whose_netpy_folder_is_root_s_alone(tmp_path):
    # through sudo, netpy is looked at by lstat, must be root's and closed to others, and only then BUILD.txt
    code = classpy()
    prefix = tmp_path / 'np'
    (prefix / 'netpy').mkdir(parents=True)
    (prefix / 'netpy' / 'BUILD.txt').write_text('NetPy 0\n')
    (prefix / 'netpy').chmod(0o755)
    r = subprocess.run([sys.executable, '-I', '-c', code, str(prefix), 'root'], capture_output=True, text=True)
    assert r.returncode == 1 and "is not root's alone" in r.stdout, r   # this account's, not root's
    r = subprocess.run([sys.executable, '-I', '-c', code, str(prefix), ''], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout == 'earlier\n', r              # as yourself, yours is fine
    if subprocess.run(['unshare', '-r', 'true'], capture_output=True).returncode != 0:
        pytest.skip('this system lets no user make a user namespace, where this account is root')

    def as_root():
        return subprocess.run(['unshare', '-r', sys.executable, '-I', '-c', code, str(prefix), 'root'],
                              capture_output=True, text=True)
    r = as_root()
    assert r.returncode == 0 and r.stdout == 'earlier\n', r
    (prefix / 'netpy').chmod(0o775)
    r = as_root()
    assert r.returncode == 1 and "is not root's alone" in r.stdout, r
    (prefix / 'netpy').chmod(0o755)
    (prefix / 'netpy' / 'BUILD.txt').unlink()
    (prefix / 'netpy' / 'BUILD.txt').symlink_to(tmp_path / 'elsewhere-BUILD.txt')
    (tmp_path / 'elsewhere-BUILD.txt').write_text('NetPy 0\n')
    r = as_root()
    assert r.returncode == 1 and 'not a plain file' in r.stdout, r
    real = tmp_path / 'real'
    (prefix / 'netpy').rename(real)
    (prefix / 'netpy').symlink_to(real)
    r = as_root()
    assert r.returncode == 1 and 'is not a folder' in r.stdout, r


def test_the_reason_the_check_gives_is_shown(full_package, tmp_path):
    # round 10 sent the one line nbrunning.py wrote to /dev/null: "could not be checked", and no why
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    stub = ('import sys\nsys.stderr.write("Traceback (most recent call last):\\n  ...\\n"\n'
            '                 "the processes could not be read: /proc/42/fd: Permission denied\\x1b[2J\\n")\n'
            'sys.exit(2)\n')
    (prefix / 'netpy' / 'nbrunning.py').write_text(stub)
    r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'nothing removed' in r.stdout, r.stdout + r.stderr
    assert '(the processes could not be read: /proc/42/fd: Permission denied?[2J)' in r.stdout, r.stdout
    said = outside(r.stdout, tmp_path)   # the reason's line names the prefix, under tmp_path
    assert 'Traceback' not in said and '\x1b' not in said and (prefix / 'bin').exists()
    (pkg / 'share' / 'nbrunning.py').write_text(stub)
    r = install(pkg, home, tmp_path / 'fresh' / 'netpy')
    assert r.returncode == 2 and 'nothing was changed' in r.stdout, r.stdout + r.stderr
    assert '(the processes could not be read: /proc/42/fd: Permission denied?[2J)' in r.stdout, r.stdout
    assert not (tmp_path / 'fresh').exists()
    (pkg / 'share' / 'nbrunning.py').write_text('import sys\nsys.exit(5)\n')
    r = install(pkg, home, tmp_path / 'fresh' / 'netpy')
    assert r.returncode == 2 and 'nbrunning.py ended with 5 and said nothing' in r.stdout, r.stdout + r.stderr


@pytest.mark.parametrize('answer,rc', [(0, 3), (2, 2)])
def test_the_second_check_says_the_earlier_netpy_is_as_it_was_and_names_the_hook_copy(full_package, tmp_path,
                                                                                      answer, rc):
    # round 10 said "nothing was changed" there, after the hook had been taken out of the settings
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'netpy' / 'BUILD.txt').write_text('the earlier NetPy\n')
    calls = recording_check(pkg, tmp_path, [10, answer])
    claude_settings(home, [OLD_HOOK, MINE])
    r = install(pkg, home, prefix, '--replace', '--remove-old-aicoder-hook')
    copies = list((home / '.claude').glob('settings.json.netpy-backup-*'))
    assert r.returncode == rc and len(calls.read_text().splitlines()) == 2, r.stdout + r.stderr
    assert 'the earlier NetPy in %s is as it was' % prefix in r.stdout, r.stdout
    assert 'nothing was changed' not in outside(r.stdout, tmp_path)
    assert len(copies) == 1 and 'kept as %s' % copies[0] in r.stdout.split('is as it was', 1)[1], r.stdout
    assert (prefix / 'netpy' / 'BUILD.txt').read_text() == 'the earlier NetPy\n'
    assert sorted(p.name for p in prefix.parent.iterdir()) == ['netpy'], list(prefix.parent.iterdir())


def test_the_second_check_that_cannot_check_leaves_the_earlier_install(full_package, tmp_path):
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'netpy' / 'BUILD.txt').write_text('the earlier NetPy\n')
    calls = recording_check(pkg, tmp_path, [10, 5])
    r = install(pkg, home, prefix, '--replace')
    assert r.returncode == 2 and 'could not be checked' in r.stdout, r.stdout + r.stderr
    assert len(calls.read_text().splitlines()) == 2
    assert (prefix / 'netpy' / 'BUILD.txt').read_text() == 'the earlier NetPy\n'
    assert sorted(p.name for p in prefix.parent.iterdir()) == ['netpy'], list(prefix.parent.iterdir())


def test_uninstall_asks_again_just_before_it_removes(full_package, tmp_path):
    # a NetPy started while the uninstaller looks at the settings (here: by the settings check itself) stops it
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    pidf = tmp_path / 'started.pid'
    (prefix / 'netpy' / 'nbguard.py').write_text(
        'import os, subprocess, sys, time\n'
        'if sys.argv[1] == "remove":\n'
        '    p = subprocess.Popen(["bash", %r], start_new_session=True, stdin=subprocess.DEVNULL,\n'
        '                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)\n'
        '    open(%r, "w").write(str(p.pid))\n'
        '    end = time.monotonic() + 20\n'
        '    while not os.path.exists("/proc/%%d/fd/255" %% p.pid) and time.monotonic() < end:\n'
        '        time.sleep(0.02)\n' % (str(prefix / 'bin' / 'netbeans'), str(pidf)))
    try:
        r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
        assert pidf.exists(), 'the NetPy was never started, so this tests nothing'
        assert r.returncode == 3 and 'running from %s' % prefix in r.stdout, r.stdout + r.stderr
        assert (prefix / 'bin' / 'netbeans').exists() and (prefix / 'netpy' / 'BUILD.txt').exists()
    finally:
        if pidf.exists():
            try:
                os.killpg(int(pidf.read_text()), signal.SIGKILL)
            except ProcessLookupError:
                pass


@pytest.mark.parametrize('answer,said', [(0, 'because a NetBeans or NetPy is running'),
                                         (2, 'because whether a NetBeans or NetPy is running could not be checked')])
def test_the_cache_step_says_why_it_left_the_cache(full_package, tmp_path, answer, said):
    pkg, home = full_package
    (pkg / 'share' / 'nbrunning.py').write_text('import sys\nsys.exit(10 if len(sys.argv) > 1 else %d)\n' % answer)
    cache = home / '.cache' / 'netpy' / '32'
    cache.mkdir(parents=True)
    (cache / 'marker').write_text('kept')
    r = install(pkg, home, tmp_path / 'inst' / 'netpy')
    assert r.returncode == 0 and "left NetPy's cache as it is, %s" % said in r.stdout, r.stdout + r.stderr
    assert (cache / 'marker').read_text() == 'kept'


def test_a_netpy_running_from_a_removed_install_stops_a_fresh_install(full_package, tmp_path):
    # the install was removed under a running NetPy: the kernel still names its files there, and a new NetPy must
    # not go in under it (the first check is asked for a fresh prefix too)
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'bin' / 'netbeans').write_text('#!/bin/sh\nsleep 60\n')
    p = started_netpy(prefix / 'bin' / 'netbeans')
    try:
        shutil.rmtree(prefix)
        r = install(pkg, home, prefix)
        assert r.returncode == 3 and 'running from %s' % prefix in r.stdout, r.stdout + r.stderr
        assert not prefix.exists()
    finally:
        stopped(p)


def test_through_sudo_uninstall_looks_at_build_txt_only_after_root_s_check(fake_sudo, tmp_path):
    # round 10 tested BUILD.txt as root, following a link there, before it knew whose the install was
    env, home = fake_sudo
    inst = fake_install(tmp_path / 'opt' / 'netpy')
    shutil.copy2(SCRIPTS[1], inst / 'netpy' / 'uninstall.sh')
    (inst / 'netpy' / 'BUILD.txt').unlink()
    (inst / 'netpy' / 'BUILD.txt').symlink_to(tmp_path / 'another-home' / 'BUILD.txt')   # leads nowhere
    r = run(['bash', inst / 'netpy' / 'uninstall.sh'], env)
    # the first thing that stops it is root's check of the install (the test account's files are not root's)
    assert r.returncode == 2 and 'remove only an install root owns' in r.stdout, r.stdout + r.stderr
    assert (inst / 'bin').exists()


def test_through_sudo_the_carried_settings_are_looked_at_as_you():
    # root never tests a name inside an earlier install's pythonlsp folder; the user does, and copies as the user
    lines = [l for l in SCRIPTS[0].read_text().splitlines() if '$OLD/netpy/pythonlsp' in l]
    assert lines
    for l in lines:
        assert '[ -f "$OLD' not in l and '[ -e "$OLD' not in l, l
        assert 'asuser test -f "$OLD/netpy/pythonlsp/$f"' in l or 'asuser cp -p -- "$OLD/netpy/pythonlsp/$f"' in l, l


def test_the_second_check_shows_the_reason_the_check_gave(full_package, tmp_path):
    # the second check, just before the earlier NetPy is moved aside, says why it could not check, as the first does
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    (prefix / 'netpy' / 'BUILD.txt').write_text('the earlier NetPy\n')
    why = 'the processes could not be read: /proc/42/fd: Permission denied'
    calls = recording_check(pkg, tmp_path, [10, 2], said=why)
    r = install(pkg, home, prefix, '--replace')
    assert r.returncode == 2 and len(calls.read_text().splitlines()) == 2, r.stdout + r.stderr
    assert ('whether NetPy is running from %s could not be checked (%s); the earlier NetPy in %s is as it was'
            % (prefix, why, prefix)) in r.stdout, r.stdout
    assert (prefix / 'netpy' / 'BUILD.txt').read_text() == 'the earlier NetPy\n'


def test_the_reason_is_cut_at_300_characters_and_a_check_that_says_nothing_is_named(full_package, tmp_path):
    pkg, home = full_package
    prefix = tmp_path / 'inst' / 'netpy'
    assert install(pkg, home, prefix).returncode == 0
    long = 'w' * 290 + '0123456789' + 'Z' * 700   # the first 300 characters end with the digits
    stub = 'import sys\nsys.stderr.write(%r)\nsys.exit(2)\n' % (long + '\n')
    (prefix / 'netpy' / 'nbrunning.py').write_text(stub)
    r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and '(%s); nothing removed' % long[:300] in r.stdout, r.stdout + r.stderr
    assert long[:301] not in outside(r.stdout, tmp_path) and (prefix / 'bin').exists()
    (pkg / 'share' / 'nbrunning.py').write_text(stub)
    r = install(pkg, home, tmp_path / 'fresh' / 'netpy')
    assert r.returncode == 2 and '(%s); nothing was changed' % long[:300] in r.stdout, r.stdout + r.stderr
    assert long[:301] not in outside(r.stdout, tmp_path) and not (tmp_path / 'fresh').exists()
    # a check that ends with neither answer and says nothing is named by its end, by the uninstaller too
    (prefix / 'netpy' / 'nbrunning.py').write_text('import sys\nsys.exit(5)\n')
    r = run(['bash', prefix / 'netpy' / 'uninstall.sh'], {'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and '(nbrunning.py ended with 5 and said nothing); nothing removed' in r.stdout, \
        r.stdout + r.stderr
    assert (prefix / 'bin').exists()


CHROOT = r'''
set -eu
N=$1; PKG=$2; MODE=$3
mount -t tmpfs -o mode=0755 tmpfs "$N"
cd "$N"
mkdir -p usr dev opt/netpy/netpy home/tester root fakebin pkg
for d in bin sbin lib lib32 lib64 libx32; do
  if [ -L "/$d" ]; then ln -s "$(readlink "/$d")" "$d"; elif [ -d "/$d" ]; then mkdir "$d"; mount --rbind "/$d" "$d"; fi
done
mount --rbind /usr usr
touch dev/null
mount --bind /dev/null dev/null
cp -a "$PKG" pkg/netpy-0
chmod -R go-w pkg
echo 'NetPy earlier' > opt/netpy/netpy/BUILD.txt
chmod 0755 opt opt/netpy home home/tester root fakebin pkg
chmod "$MODE" opt/netpy/netpy
printf '#!/bin/sh\necho "tester:x:1000:1000::/home/tester:/bin/bash"\n' > fakebin/getent
printf '#!/bin/sh\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n' > fakebin/runuser
chmod 0755 fakebin/getent fakebin/runuser
exec chroot "$N" /usr/bin/env -i HOME=/root PATH=/fakebin:/usr/bin:/bin SUDO_USER=tester \
  /bin/bash /pkg/netpy-0/install.sh --prefix /opt/netpy --replace
'''


def test_through_sudo_the_classification_is_made_in_root_s_mode(full_package, tmp_path):
    # through sudo, the installer tells the classification so: an earlier install whose netpy folder its group may
    # change is not one root may take as NetPy's. Built in a user and mount namespace, where this account is root
    # (id -u says 0 for it), and a chroot onto a tmpfs of that namespace, whose folders are all root's there, so
    # that root's checks of the package and the prefix pass and the classification is what decides
    if subprocess.run(['unshare', '-r', '-m', 'true'], capture_output=True).returncode != 0:
        pytest.skip('this system lets no user make a user and mount namespace (unshare -r -m)')
    pkg, _ = full_package
    script = tmp_path / 'chroot.sh'
    script.write_text(CHROOT)
    out = {}
    for mode in ('0755', '0775'):
        n = tmp_path / ('root-' + mode)
        n.mkdir()
        out[mode] = run(['unshare', '-r', '-m', 'bash', script, n, pkg, mode], {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin'},
                        timeout=120)
    # the control: root's alone, it is the earlier NetPy, and the installer goes on to the running check (which
    # cannot read /proc in this chroot)
    r = out['0755']
    assert r.returncode == 2 and 'not a NetPy install' not in outside(r.stdout, tmp_path), r.stdout + r.stderr
    assert 'whether NetPy is running from /opt/netpy could not be checked' in r.stdout, r.stdout + r.stderr
    r = out['0775']
    assert r.returncode == 2, r.stdout + r.stderr
    assert ("refused: /opt/netpy exists and is not a NetPy install (/opt/netpy/netpy is not root's alone)"
            in r.stdout), r.stdout + r.stderr
