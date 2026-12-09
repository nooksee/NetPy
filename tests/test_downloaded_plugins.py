"""Pinned publisher NBMs share the exact-input gate without synthetic build records."""
import json
import zipfile

import pytest

from netpy_build import assemble, cli, fetch, pins


@pytest.fixture
def downloaded(tmp_path):
    cache = tmp_path / 'cache'
    cache.mkdir()
    plugins = tmp_path / 'plugins'
    plugins.mkdir()
    javac = cache / 'javac.nbm'
    javac.write_bytes(b'javac')
    nbm = cache / 'close-1.nbm'
    with zipfile.ZipFile(nbm, 'w') as z:
        z.writestr('Info/info.xml', '<module><manifest OpenIDE-Module="example.close" OpenIDE-Module-Name="Close Tabs" OpenIDE-Module-Specification-Version="1"/></module>')
    pin = {'name': 'Close Tabs', 'file': nbm.name, 'module': 'example.close', 'version': '1',
           'url': 'https://example.invalid/close.nbm', 'sha256': pins.digest(nbm)}
    p = {'plugins': [], 'nbjavac': {'file': javac.name, 'sha256': pins.digest(javac)}, 'downloaded_plugins': [pin]}
    return cache, plugins, p, nbm, javac


def test_downloads_are_resolved_and_have_download_not_build_provenance(downloaded):
    cache, plugdir, p, nbm, javac = downloaded
    inputs = assemble.resolve_plugins(cache, plugdir, p)
    assert set(inputs) == {nbm, javac}
    records = assemble.plugin_records(cache, p, inputs)
    assert records[str(nbm)]['kind'] == 'download'
    assert records[str(nbm)]['url'] == p['downloaded_plugins'][0]['url']
    assert 'tests' not in records[str(nbm)]


@pytest.mark.parametrize('fault', ['corrupt', 'missing', 'extra', 'duplicate', 'wrong_name', 'wrong_module', 'wrong_version'])
def test_download_input_refusals(downloaded, fault):
    cache, plugdir, p, nbm, javac = downloaded
    inputs = [nbm, javac]
    if fault == 'corrupt':
        nbm.write_bytes(b'corrupt')
    elif fault == 'missing':
        inputs.remove(nbm)
    elif fault == 'extra':
        extra = plugdir / 'withdrawn-project-info.nbm'
        extra.write_bytes(b'not authorized')
        inputs.append(extra)
    elif fault == 'duplicate':
        inputs.append(javac)
    else:
        key = {'wrong_name': 'name', 'wrong_module': 'module', 'wrong_version': 'version'}[fault]
        p['downloaded_plugins'][0][key] = 'wrong'
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, inputs)


def test_missing_download_and_extra_nbm_are_refused_by_the_shared_resolver(downloaded):
    cache, plugdir, p, nbm, javac = downloaded
    nbm.unlink()
    with pytest.raises(SystemExit):
        assemble.resolve_plugins(cache, plugdir, p)


def test_fetch_downloads_only_absent_inputs_then_rechecks_every_digest(downloaded, monkeypatch):
    cache, plugdir, p, nbm, javac = downloaded
    payload = nbm.read_bytes()
    nbm.unlink()
    for key in ('netbeans', 'jdk'):
        file = cache / (key + '.bin')
        file.write_bytes(b'core')
        p[key] = {'file': file.name, 'sha256': pins.digest(file)}
    p['nbjavac']['signature'] = {}
    p['downloaded_metadata'] = [{'file': 'm2/example/a.pom', 'url': 'https://example.invalid/a.pom',
                                 'sha256': __import__('hashlib').sha256(b'pom').hexdigest()}]
    calls = []
    def download(url, path):
        calls.append(url)
        path.write_bytes(b'pom' if url.endswith('.pom') else payload)
    monkeypatch.setattr(fetch.pins, 'load', lambda: p)
    monkeypatch.setattr(fetch, 'download', download)
    monkeypatch.setattr(fetch.shutil, 'which', lambda name: None)
    fetch.fetch(cache)
    assert len(calls) == 2
    fetch.fetch(cache)
    assert len(calls) == 2
    nbm.write_bytes(b'bad bytes')
    with pytest.raises(SystemExit):
        fetch.fetch(cache)


def test_plan_and_assemble_use_the_same_resolved_input_set(downloaded, monkeypatch):
    cache, plugdir, p, nbm, javac = downloaded
    p['netpy'] = {'version': cli.__version__}
    p['netbeans'] = {'file': 'archive.zip'}
    monkeypatch.setattr(cli.pins, 'load', lambda: p)
    monkeypatch.setattr(cli, 'check_checkout', lambda: None)
    monkeypatch.setattr(cli, 'cache', lambda: cache)
    monkeypatch.setattr(cli, '_paths', lambda: (cache / 'b', plugdir, cache / 'keep', cache / 'pkg', cache / 'pkg/netpy'))
    seen = {}
    def step(name, function, *args):
        seen[name] = args[-1]
        return []
    monkeypatch.setattr(cli, 'step', step)
    assert cli.main(['plan']) == 0
    assert cli.main(['assemble']) == 0
    assert seen['plan'] == seen['assemble'] == [javac, nbm]
