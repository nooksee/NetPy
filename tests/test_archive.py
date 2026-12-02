from netpy_build import archive
from conftest import jar_bytes, module_xml


def test_a_module_is_what_config_modules_names(make_archive):
    z = make_archive({
        'netbeans/ide/modules/org-example-a.jar': jar_bytes({'OpenIDE-Module': 'org.example.a/1',
                                                              'OpenIDE-Module-Module-Dependencies': 'org.example.b > 1.0'}),
        'netbeans/ide/config/Modules/org-example-a.xml': module_xml('modules/org-example-a.jar'),
        'netbeans/ide/modules/org-example-b.jar': jar_bytes({'OpenIDE-Module': 'org.example.b'}),
        'netbeans/ide/config/Modules/org-example-b.xml': module_xml('modules/org-example-b.jar', 'autoload'),
    })
    mods = archive.load(z)
    assert set(mods) == {'org.example.a', 'org.example.b'}
    assert mods['org.example.a']['deps'] == ['org.example.b']
    assert mods['org.example.b']['kind'] == 'autoload'


def test_a_library_jar_with_osgi_headers_is_not_a_module(make_archive):
    # before 2026-12-01 such jars (modules/ext/, java/maven/lib/) were counted as modules and hid the real ones
    z = make_archive({
        'netbeans/platform/modules/com-google-guava.jar': jar_bytes({'OpenIDE-Module': 'com.google.guava'}),
        'netbeans/platform/config/Modules/com-google-guava.xml': module_xml('modules/com-google-guava.jar', 'autoload'),
        'netbeans/java/maven/lib/guava-33.jar': jar_bytes({'Bundle-SymbolicName': 'com.google.guava'}),
        'netbeans/platform/modules/ext/slf4j-api.jar': jar_bytes({'Bundle-SymbolicName': 'slf4j.api'}),
    })
    mods = archive.load(z)
    assert set(mods) == {'com.google.guava'}
    assert mods['com.google.guava']['path'] == 'platform/modules/com-google-guava.jar'


def test_boot_jars_count_only_with_an_openide_header(make_archive):
    z = make_archive({
        'netbeans/platform/lib/boot.jar': jar_bytes({'OpenIDE-Module': 'org.netbeans.bootstrap/1'}),
        'netbeans/platform/lib/plain.jar': jar_bytes({'Bundle-SymbolicName': 'plain'}),
    })
    mods = archive.load(z)
    assert set(mods) == {'org.netbeans.bootstrap'} and mods['org.netbeans.bootstrap']['kind'] == 'boot'


def test_optional_osgi_imports_are_not_needs():
    f = archive.fields({'Import-Package': 'a.b;version="[1,2)",c.d;resolution:=optional,e.f'})
    assert f['imports'] == ['a.b', 'e.f']
