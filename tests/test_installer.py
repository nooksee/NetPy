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
