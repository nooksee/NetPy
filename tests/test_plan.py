from netpy_build import archive, plan


def mod(cluster='ide', kind='regular', deps=(), requires=(), provides=(), imports=(), exports=(), size=1):
    return dict(cluster=cluster, path='%s/m.jar' % cluster, conf=None, kind=kind, tracking=None, files=[], size=size,
                deps=list(deps), requires=list(requires), provides=list(provides), imports=list(imports),
                exports=list(exports), public=[])


def test_closure_follows_deps_tokens_and_imports():
    mods = {'a': mod(deps=['b'], requires=['tok']), 'b': mod(imports=['p.q', 'java.util']),
            'c': mod(provides=['tok']), 'd': mod(exports=['p.q']), 'unused': mod()}
    needs = archive.resolver(mods, {'java.util'})
    assert plan.closure(mods, ['a'], needs) == {'a', 'b', 'c', 'd'}


def test_an_eager_module_joins_when_all_its_needs_are_kept():
    mods = {'a': mod(), 'bridge': mod(kind='eager', deps=['a']), 'other': mod(kind='eager', deps=['missing-x', 'z']),
            'z': mod()}
    needs = archive.resolver(mods, set())
    assert plan.closure(mods, ['a'], needs) == {'a', 'bridge'}


def test_read_base_skips_comments_and_blanks(tmp_path):
    f = tmp_path / 'base.txt'
    f.write_text('# a comment\norg.a\n\norg.b\n')
    assert plan.read_base(f) == ['org.a', 'org.b']


def test_the_shipped_base_list_is_sorted_and_unique():
    names = plan.read_base(plan.Path(__file__).resolve().parents[1] / 'config' / 'base-modules.txt')
    assert names == sorted(set(names))
    assert 'org.netbeans.modules.maven' in names and 'org.netbeans.modules.ide.branding' in names


def test_needed_follows_needs_inside_the_plan_without_eager_additions():
    mods = {'a': mod(deps=['b']), 'b': mod(), 'eager': mod(kind='eager', deps=['a']), 'outside': mod()}
    needs = archive.resolver(mods, set())
    assert plan.needed(mods, ['a'], needs, {'a', 'b', 'eager'}) == {'a', 'b'}
    assert plan.needed(mods, ['a'], needs, {'a'}) == {'a'}


def test_features_off_names_only_planned_modules():
    root = plan.Path(__file__).resolve().parents[1] / 'config'
    off = plan.read_base(root / 'features-off.txt')
    assert off and all(c.startswith('org.netbeans.modules.websvc.') for c in off)
