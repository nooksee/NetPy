import shutil
import subprocess

import pytest

from netpy_build.paths import REPO

SCRIPTS = [REPO / 'installer' / 'install.sh', REPO / 'installer' / 'uninstall.sh', REPO / 'build.sh']


@pytest.mark.parametrize('script', SCRIPTS, ids=lambda p: p.name)
def test_the_scripts_parse(script):
    assert subprocess.run(['bash', '-n', str(script)]).returncode == 0


def test_help_needs_no_package(tmp_path):
    for s in SCRIPTS[:2]:
        r = subprocess.run(['bash', str(s), '--help'], capture_output=True, text=True)
        assert r.returncode == 0 and '--prefix' in r.stdout and 'set -euo' not in r.stdout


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


def test_a_leftover_aicoder_hook_is_refused_and_nothing_changes(fake_package):
    pkg, home = fake_package
    f = claude_settings(home, [OLD_HOOK, MINE])
    before = f.read_bytes()
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', str(home / 'np')], capture_output=True, text=True,
                       env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 2 and 'AI Coder 1.6.8' in r.stdout and '127.0.0.1' not in r.stdout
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


def test_a_users_own_http_hook_is_not_taken_for_the_old_one(fake_package):
    pkg, home = fake_package
    f = claude_settings(home, [{'matcher': 'Bash', 'hooks': [{'type': 'http', 'url': 'http://localhost:8080/log'}]}])
    before = f.read_bytes()
    r = subprocess.run(['bash', str(pkg / 'install.sh'), '--prefix', str(home / 'np')], capture_output=True, text=True,
                       env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert 'AI Coder 1.6.8' not in r.stdout and f.read_bytes() == before


def test_uninstall_purge_keeps_a_copy_of_the_settings_first(tmp_path):
    import tarfile
    home = tmp_path / 'home'
    prefix = home / '.local' / 'share' / 'netpy'
    (prefix / 'netpy').mkdir(parents=True)
    (prefix / 'bin').mkdir()
    (prefix / 'netpy' / 'BUILD.txt').write_text('NetPy test\n')
    (prefix / 'netpy' / 'TOP-LEVEL.txt').write_text('bin\nnetpy\nnetpy.svg\n')
    (prefix / 'mine.txt').write_text('not NetPy')
    (home / '.netpy' / '32' / 'config').mkdir(parents=True)
    (home / '.netpy' / '32' / 'config' / 'a.xml').write_text('setting')
    r = subprocess.run(['bash', str(SCRIPTS[1]), '--prefix', str(prefix), '--purge'], capture_output=True, text=True,
                       env={'HOME': str(home), 'PATH': '/usr/bin:/bin'})
    assert r.returncode == 0, r.stdout + r.stderr
    kept = list(home.glob('netpy-settings-*.tar.gz'))
    assert len(kept) == 1 and '.netpy/32/config/a.xml' in tarfile.open(kept[0]).getnames()
    assert not (home / '.netpy').exists()
    assert (prefix / 'mine.txt').exists() and not (prefix / 'bin').exists()   # only NetPy's own names go
