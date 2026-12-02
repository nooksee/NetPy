"""The build record and test-summary checks, the Maven project check and the third-party list."""
import json

import pytest

from netpy_build import assemble, fetch, pins, testinstall, thirdparty

SUREFIRE_OK = '''[INFO] Tests run: 6, Failures: 0, Errors: 0, Skipped: 0, Time elapsed: 0.03 s -- in a.FooTest
[INFO]
[INFO] Results:
[INFO]
[INFO] Tests run: 34, Failures: 0, Errors: 0, Skipped: 0
[INFO]
[INFO] BUILD SUCCESS
'''


def test_the_summary_is_the_line_after_results_not_a_class_line():
    assert fetch.test_summary(SUREFIRE_OK) == ('Tests run: 34, Failures: 0, Errors: 0, Skipped: 0', 34, 0, 0)


def test_a_summary_with_failures_or_flakes_is_read_as_such():
    log = '[INFO] Results:\n[ERROR] Failures:\n[ERROR]   a.FooTest.x:3\n[ERROR] Tests run: 9, Failures: 1, Errors: 0, Skipped: 0\n'
    assert fetch.test_summary(log)[2:] == (1, 0)
    flaky = '[INFO] Results:\n[WARNING] Tests run: 9, Failures: 0, Errors: 0, Skipped: 0, Flakes: 1\n'
    assert fetch.test_summary(flaky)[1] == 9


def test_no_results_section_is_no_summary():
    assert fetch.test_summary('[INFO] Tests run: 6, Failures: 0, Errors: 0, Skipped: 0 -- in a.FooTest\n') is None


@pytest.fixture
def pinned(tmp_path):
    cache = tmp_path / 'cache'
    cache.mkdir()
    javac = cache / 'nbjavac.nbm'
    javac.write_bytes(b'javac')
    plugdir = tmp_path / 'plugins'
    plugdir.mkdir()
    nbm = plugdir / 'p-1.nbm'
    nbm.write_bytes(b'plugin')
    p = {'nbjavac': {'file': 'nbjavac.nbm', 'sha256': pins.digest(javac)},
         'plugins': [{'name': 'P', 'repo': 'https://github.com/nooksee/P.git', 'commit': 'c' * 40, 'nbm': 'target/p-1.nbm'}]}
    rec = {'name': 'P', 'repo': p['plugins'][0]['repo'], 'commit': 'c' * 40, 'sha256': pins.digest(nbm), 'tests': 'Tests run: 1'}
    (plugdir / 'p-1.nbm.json').write_text(json.dumps(rec))
    return cache, p, [nbm, javac], rec


def test_records_are_accepted_when_they_match_the_pins_and_the_files(pinned):
    cache, p, plugins, rec = pinned
    out = assemble.plugin_records(cache, p, plugins)
    assert out[str(plugins[1])] is None and out[str(plugins[0])]['commit'] == 'c' * 40


def test_a_plugin_without_its_record_or_with_another_file_is_refused(pinned):
    cache, p, plugins, rec = pinned
    plugins[0].write_bytes(b'not the built plugin')
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins)
    (plugins[0].parent / 'p-1.nbm.json').unlink()
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins)


def test_a_record_for_another_commit_or_a_missing_plugin_is_refused(pinned):
    cache, p, plugins, rec = pinned
    rec['commit'] = 'd' * 40
    (plugins[0].parent / 'p-1.nbm.json').write_text(json.dumps(rec))
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins)
    with pytest.raises(SystemExit):
        assemble.plugin_records(cache, p, plugins[1:])


def write_prefs(userdir, lines):
    d = userdir / 'config' / 'Preferences' / 'org' / 'netbeans' / 'modules'
    d.mkdir(parents=True)
    (d / 'projectui.properties').write_text('\n'.join(lines) + '\n')


def test_the_maven_check_reads_netbeans_own_spelling(tmp_path):
    proj, cache, userdir = tmp_path / 'maven demo', tmp_path / 'cache', tmp_path / 'u'
    proj.mkdir()
    (cache / 'index' / 's3' / 'java' / '16' / 'classes' / 'demo').mkdir(parents=True)
    (cache / 'index' / 's3' / 'java' / '16' / 'classes' / 'demo' / 'App.sig').write_bytes(b'')
    write_prefs(userdir, ['openProjectsDisplayNames.0=NetPy Maven Demo',
                          'openProjectsURLs.0=file:%s/' % str(proj).replace(' ', '%20')])
    assert testinstall.maven_project_opened(userdir, proj, cache) is True


def test_the_maven_check_refuses_a_project_open_under_its_folder_name(tmp_path):
    proj, cache, userdir = tmp_path / 'maven-demo', tmp_path / 'cache', tmp_path / 'u'
    proj.mkdir()
    write_prefs(userdir, ['openProjectsDisplayNames.0=maven-demo', 'openProjectsURLs.0=file:%s/' % proj])
    assert testinstall.maven_project_opened(userdir, proj, cache) is not True


def test_pack_needs_a_pass_for_the_tree_as_it_is(tmp_path):
    pkg = tmp_path / 'netpy-0'
    pkg.mkdir()
    (pkg / 'VERSION').write_text('0\n')
    with pytest.raises(SystemExit):
        testinstall.check_pass(pkg)
    testinstall.write_pass(pkg)
    testinstall.check_pass(pkg)
    (pkg / 'VERSION').write_text('1\n')
    with pytest.raises(SystemExit):
        testinstall.check_pass(pkg)


def test_a_bundled_jar_is_named_by_its_bytes_and_its_pom_licence(tmp_path):
    m2 = tmp_path / 'm2'
    art = m2 / 'org' / 'example' / 'lib' / '1.2'
    art.mkdir(parents=True)
    (art / 'lib-1.2.jar').write_bytes(b'jar bytes')
    (art / 'lib-1.2.pom').write_text('<project xmlns="http://maven.apache.org/POM/4.0.0"><parent><groupId>org.example'
                                     '</groupId><artifactId>parent</artifactId><version>9</version></parent></project>')
    par = m2 / 'org' / 'example' / 'parent' / '9'
    par.mkdir(parents=True)
    (par / 'parent-9.pom').write_text('<project><licenses><license><name>MIT License</name></license></licenses></project>')
    cluster = tmp_path / 'netpy'
    (cluster / 'modules' / 'ext' / 'x').mkdir(parents=True)
    (cluster / 'modules' / 'ext' / 'x' / 'lib.jar').write_bytes(b'jar bytes')
    out = tmp_path / 'THIRD-PARTY.txt'
    assert thirdparty.write(cluster, m2, out) == 1
    assert 'org.example:lib:1.2; licence: MIT License' in out.read_text()
