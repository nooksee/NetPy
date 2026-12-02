import hashlib

import pytest

from netpy_build import lock


def test_render_pins_one_wheel_per_package_by_its_hash(tmp_path):
    w = tmp_path / 'w'
    w.mkdir()
    (w / 'python_lsp_server-1.15.0-py3-none-any.whl').write_bytes(b'one')
    (w / 'Black-25.1.0-cp314-cp314-manylinux_2_28_x86_64.whl').write_bytes(b'two')
    text = lock.render('python-lsp-server==1.15.0\nblack==25.1.0\n', w)
    out = tmp_path / 'pylsp.lock'
    out.write_text(text)
    assert lock.read(out) == [('black', '25.1.0', hashlib.sha256(b'two').hexdigest()),
                              ('python-lsp-server', '1.15.0', hashlib.sha256(b'one').hexdigest())]


def test_render_refuses_a_missing_or_extra_wheel_or_a_loose_pin(tmp_path):
    w = tmp_path / 'w'
    w.mkdir()
    (w / 'a-1.0-py3-none-any.whl').write_bytes(b'a')
    with pytest.raises(SystemExit):
        lock.render('a==1.0\nb==2.0\n', w)
    with pytest.raises(SystemExit):
        lock.render('', w)
    with pytest.raises(SystemExit):
        lock.render('a>=1.0\n', w)


def test_read_refuses_text_it_did_not_write(tmp_path):
    f = tmp_path / 'x.lock'
    f.write_text('a==1.0\n')
    with pytest.raises(SystemExit):
        lock.read(f)


def test_the_shipped_lock_reads_and_holds_the_server_and_pip():
    rows = lock.read()
    names = {lock.norm(r[0]) for r in rows}
    assert {'pip', 'python-lsp-server', 'pytest', 'black', 'poetry'} <= names


def test_pip_sees_no_user_configuration(tmp_path):
    env = lock.pip_env(tmp_path)
    assert env['PIP_CONFIG_FILE'] == '/dev/null' and env['PYTHONNOUSERSITE'] == '1' and env['HOME'] == str(tmp_path)
