import zipfile

import pytest

from netpy_build import assemble
from conftest import jar_bytes


def branded_jar(tmp_path, text):
    j = tmp_path / 'core_nb.jar'
    j.write_bytes(jar_bytes({}, {'org/netbeans/core/startup/Bundle_nb.properties': text, 'other.txt': 'kept'}))
    return j


def test_rebrand_sets_each_key_and_says_it_changed_the_file(tmp_path):
    j = branded_jar(tmp_path, '# Licensed to the ASF\ncurrentVersion=Apache NetBeans IDE {0}\nAWT_AppClassName=NetBeans\n')
    assemble.rebrand_jar(j, 'org/netbeans/core/startup/Bundle_nb.properties',
                         {'currentVersion': 'NetPy 1.2.3', 'AWT_AppClassName': 'NetPy'})
    z = zipfile.ZipFile(j)
    text = z.read('org/netbeans/core/startup/Bundle_nb.properties').decode('iso-8859-1')
    assert 'currentVersion=NetPy 1.2.3\n' in text and 'AWT_AppClassName=NetPy\n' in text
    assert text.startswith(assemble.CHANGED)
    assert z.read('other.txt') == b'kept'


def test_rebrand_refuses_a_key_that_is_not_there_exactly_once(tmp_path):
    j = branded_jar(tmp_path, 'currentVersion=a\ncurrentVersion=b\n')
    with pytest.raises(SystemExit):
        assemble.rebrand_jar(j, 'org/netbeans/core/startup/Bundle_nb.properties', {'currentVersion': 'x'})
    with pytest.raises(SystemExit):
        assemble.rebrand_jar(j, 'org/netbeans/core/startup/Bundle_nb.properties', {'nosuchkey': 'x'})


def test_configure_moves_both_roots_and_says_so(tmp_path):
    conf = tmp_path / 'netbeans.conf'
    conf.write_text('netbeans_default_userdir="${DEFAULT_USERDIR_ROOT}/32"\n'
                    'netbeans_default_cachedir="${DEFAULT_CACHEDIR_ROOT}/32"\n'
                    'netbeans_default_options="-J-XX:+UseStringDeduplication"\n#netbeans_jdkhome="/path/to/jdk"\n')
    assemble.configure(conf)
    s = conf.read_text()
    assert 'DEFAULT_USERDIR_ROOT="${HOME}/.netpy"\nnetbeans_default_userdir="${DEFAULT_USERDIR_ROOT}/32"' in s
    assert 'DEFAULT_CACHEDIR_ROOT="${HOME}/.cache/netpy"' in s and 'netbeans_jdkhome="${BASEDIR}/jdk"' in s
    assert '-J-Dnetbeans.python.lsp.dir=\\"${BASEDIR}/netpy/pythonlsp\\"' in s
    assert s.count('-J-Dnetbeans.projects.dir=\\"${HOME}/NetPyProjects\\"') == 1
    assert s.startswith(assemble.CHANGED)
    assert (tmp_path / 'netbeans.conf.orig').exists()


def test_plugin_locale_jar_preserves_master_and_name_and_tracks_crc(tmp_path):
    import zlib
    cluster = tmp_path / 'netpy'
    (cluster / 'modules').mkdir(parents=True)
    (cluster / 'update_tracking').mkdir()
    master = cluster / 'modules/org-example-markdown.jar'
    master.write_bytes(jar_bytes({'OpenIDE-Module-Localizing-Bundle': 'actual/path/Bundle.properties'},
                                {'actual/path/Bundle.properties': 'OpenIDE-Module-Name=Kept Name\nOpenIDE-Module-Display-Category=Editing\n'}))
    original = master.read_bytes()
    tracking = cluster / 'update_tracking/org-example-markdown.xml'
    tracking.write_text('<module><module_version><file crc="1" name="modules/org-example-markdown.jar"/></module_version></module>')
    locale = assemble.plugin_branding(cluster, 'org.example.markdown', {'OpenIDE-Module-Display-Category': 'Base IDE'})
    assert master.read_bytes() == original
    with zipfile.ZipFile(locale) as z:
        text = z.read('actual/path/Bundle_nb.properties').decode('iso-8859-1')
        assert 'OpenIDE-Module-Display-Category=Base IDE\n' in text
        assert 'OpenIDE-Module-Name' not in text
    assert 'name="modules/locale/org-example-markdown_nb.jar"' in tracking.read_text()
    assert 'crc="%d"' % (zlib.crc32(locale.read_bytes()) & 0xffffffff) in tracking.read_text()


@pytest.mark.parametrize('text', ['OpenIDE-Module-Name=Kept\n',
                                'OpenIDE-Module-Display-Category=one\nOpenIDE-Module-Display-Category=two\n'])
def test_plugin_branding_refuses_missing_or_duplicate_master_key(tmp_path, text):
    cluster = tmp_path / 'netpy'
    (cluster / 'modules').mkdir(parents=True)
    (cluster / 'update_tracking').mkdir()
    master = cluster / 'modules/org-example-markdown.jar'
    master.write_bytes(jar_bytes({'OpenIDE-Module-Localizing-Bundle': 'actual/Bundle.properties'}, {'actual/Bundle.properties': text}))
    track = cluster / 'update_tracking/org-example-markdown.xml'
    track.write_text('<module><module_version></module_version></module>')
    before = master.read_bytes(), track.read_bytes()
    with pytest.raises(SystemExit):
        assemble.plugin_branding(cluster, 'org.example.markdown', {'OpenIDE-Module-Display-Category': 'Base IDE'})
    assert before == (master.read_bytes(), track.read_bytes())
    assert not list(cluster.glob('modules/locale/*.jar'))


def test_the_licence_text_comes_out_of_info_xml_unescaped():
    info = '<module><license name="D46EB9AD">MIT License\n\nCopyright (c) 2026 A &amp; B &lt;x&gt;\n</license></module>'
    assert assemble.licence_text(info) == 'MIT License\n\nCopyright (c) 2026 A & B <x>\n'
    with pytest.raises(SystemExit):
        assemble.licence_text('<module></module>')


def test_switch_on_removes_only_the_named_overrides_and_their_tracking_lines(tmp_path):
    app = tmp_path / 'app'
    mods_dir = app / 'ergonomics' / 'config' / 'Modules'
    mods_dir.mkdir(parents=True)
    (app / 'ergonomics' / 'update_tracking').mkdir()
    def override(cnb, enabled):
        f = mods_dir / (cnb.replace('.', '-') + '.xml')
        f.write_text('<module name="%s">\n    <param name="enabled">%s</param>\n</module>\n' % (cnb, enabled))
        return 'config/Modules/' + f.name
    rels = [override('org.a.maven', 'false'), override('org.a.kept.off', 'false'), override('org.a.on.already', 'true')]
    track = app / 'ergonomics' / 'update_tracking' / 'org-netbeans-modules-ide-ergonomics.xml'
    track.write_text('<module codename="org.netbeans.modules.ide.ergonomics">\n' +
                     ''.join('        <file crc="1" name="%s"/>\n' % r for r in rels) + '</module>\n')
    done = assemble.switch_on(app, {'org.a.maven', 'org.a.on.already'})
    assert done == ['org.a.maven']
    erg = app / 'ergonomics'
    assert not (erg / rels[0]).exists() and (erg / rels[1]).exists() and (erg / rels[2]).exists()
    t = track.read_text()
    assert rels[0] not in t and rels[1] in t and rels[2] in t
