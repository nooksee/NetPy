"""Assemble the NetPy package tree from the Apache NetBeans archive, the planned modules and the plugins.

The tree, OUTDIR/netpy-<version>:
  install.sh, uninstall.sh, README.md, LICENSE, NOTICE, VERSION   from the checkout
  app/        NetBeans 32 trimmed to the plan, NetPy's name, the bundled Java (app/jdk), the plugins in a
              cluster of their own (app/netpy) with their licence texts (app/netpy/licenses/), the list of the
              libraries they bundle (app/netpy/THIRD-PARTY.txt), pins.json, and BUILD.txt naming every input by
              digest and each plugin by repository, commit and test result
  defaults/   the user-folder settings a first install starts from
  share/      the launcher entry template, the icon, running.py (the installer's running check)
Steps: check the downloads against pins.json; unpack; remove every module outside the plan as NetBeans' own
Uninstall does (never a file a kept module also lists; a cluster left empty goes whole); netbeans.conf (bundled
Java; the user folder root ~/.netpy and the cache root ~/.cache/netpy, so nothing is written under ~/.netbeans;
4 GB; the Python server inside the install, quoted as the file quotes its own entries because bin/netbeans passes
them through eval); NetPy's name in the branding jars; the bundled Java; the plugins with update_tracking records
the Plugins window can use; fresh .lastModified stamps. Every file of the archive that NetPy changes says so in
a comment (Apache-2.0 section 4(b)). Times are UTC.
"""
import html
import io
import json
import re
import shutil
import subprocess
import tarfile
import time
import zipfile
import zlib
from pathlib import Path

from . import archive, pins
from .paths import REPO

CLUSTER = 'netpy'
WINDOW_CLASS = 'NetPy'
CHANGED = '# Changed by NetPy (github.com/nooksee/NetPy): '


def utc() -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def rebrand_jar(jar: Path, entry: str, values: dict) -> None:
    """Set each key of values in the properties file `entry` inside `jar`; refuse unless each occurs once."""
    src = zipfile.ZipFile(jar)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as dst:
        hit = False
        for info in src.infolist():
            data = src.read(info)
            if info.filename == entry:
                hit = True
                text = data.decode('iso-8859-1')
                text = CHANGED + 'set %s.\n' % ', '.join(sorted(values)) + text
                for k, v in values.items():
                    text, n = re.subn(r'(?m)^%s=.*$' % re.escape(k), lambda m, k=k, v=v: '%s=%s' % (k, v), text)
                    if n != 1:
                        raise SystemExit('refused: %s!%s has not exactly one %s' % (jar.name, entry, k))
                data = text.encode('iso-8859-1')
            dst.writestr(info, data)
    src.close()
    if not hit:
        raise SystemExit('refused: %s has no %s' % (jar.name, entry))
    jar.write_bytes(buf.getvalue())


def branding(version: str) -> dict:
    return {
        'nb/core/locale/core_nb.jar': ('org/netbeans/core/startup/Bundle_nb.properties', {
            'currentVersion': 'NetPy %s' % version, 'AWT_AppClassName': WINDOW_CLASS}),
        'nb/modules/locale/org-netbeans-core-windows_nb.jar': ('org/netbeans/core/windows/view/ui/Bundle_nb.properties', {
            'CTL_MainWindow_Title': '{1} - NetPy', 'CTL_MainWindow_Title_No_Project': 'NetPy'}),
    }


def plugin_branding(cluster: Path, codename: str, values: dict) -> Path:
    """Write one tracked locale jar; leave the master unchanged and validate its declared keys first."""
    dash = codename.split('/')[0].replace('.', '-')
    master = cluster / 'modules' / (dash + '.jar')
    with zipfile.ZipFile(master) as z:
        bundle = archive.manifest(z.read('META-INF/MANIFEST.MF')).get('OpenIDE-Module-Localizing-Bundle', '')
        if not bundle.endswith('.properties') or z.namelist().count(bundle) != 1:
            raise SystemExit('refused: %s has no single declared localizing bundle' % master.name)
        if bundle.startswith('/') or '..' in bundle.split('/'):
            raise SystemExit('refused: unsafe localizing bundle in ' + master.name)
        text = z.read(bundle).decode('iso-8859-1')
    for key in values:
        if len(re.findall(r'(?m)^%s=.*$' % re.escape(key), text)) != 1:
            raise SystemExit('refused: %s has not exactly one %s' % (master.name, key))
    rel = 'modules/locale/%s_nb.jar' % dash
    locale = cluster / rel
    track = cluster / 'update_tracking' / (dash + '.xml')
    tracking = track.read_text()
    if locale.exists() or rel in tracking or tracking.count('</module_version>') != 1:
        raise SystemExit('refused: duplicate locale jar or ambiguous tracking for ' + codename)
    content = CHANGED + 'plugin locale overrides.\n' + ''.join('%s=%s\n' % (k, v) for k, v in sorted(values.items()))
    data = content.encode('iso-8859-1')
    locale.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(locale, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr(bundle[:-len('.properties')] + '_nb.properties', data)
    row = '        <file crc="%d" name="%s"/>\n' % (zlib.crc32(locale.read_bytes()) & 0xffffffff, rel)
    track.write_text(tracking.replace('</module_version>', row + '    </module_version>'))
    return locale


def configure(conf: Path) -> None:
    shutil.copy2(conf, str(conf) + '.orig')
    s = conf.read_text()

    def rep(old, new):
        nonlocal s
        if s.count(old) != 1:
            raise SystemExit('refused: netbeans.conf has not exactly one of: ' + old)
        s = s.replace(old, new)

    # The roots too, not only the folders under them: the launcher passes the user folder root to the IDE as
    # netbeans.default_userdir_root, where NetBeans and AI Coder keep files of their own.
    rep('netbeans_default_userdir="${DEFAULT_USERDIR_ROOT}/32"',
        'DEFAULT_USERDIR_ROOT="${HOME}/.netpy"\nnetbeans_default_userdir="${DEFAULT_USERDIR_ROOT}/32"')
    rep('netbeans_default_cachedir="${DEFAULT_CACHEDIR_ROOT}/32"',
        'DEFAULT_CACHEDIR_ROOT="${HOME}/.cache/netpy"\nnetbeans_default_cachedir="${DEFAULT_CACHEDIR_ROOT}/32"')
    rep('#netbeans_jdkhome="/path/to/jdk"', 'netbeans_jdkhome="${BASEDIR}/jdk"')
    o = 'netbeans_default_options="'
    if '-J-Xmx' in s.split(o, 1)[1].split('"', 1)[0]:
        raise SystemExit('refused: netbeans.conf already sets -J-Xmx')
    rep(o, o + '-J-Xmx4g -J-Dnetbeans.python.lsp.dir=\\"${BASEDIR}/%s/pythonlsp\\" '
           '-J-Dnetbeans.projects.dir=\\"${HOME}/NetPyProjects\\" '
           '-J-Daicoder.store.dir=\\"${DEFAULT_USERDIR_ROOT}/.aicoder\\" '
           '-J-Djavafx.cachedir=\\"${DEFAULT_CACHEDIR_ROOT}/openjfx\\" ' % CLUSTER)
    s = (CHANGED + 'the user folder and cache roots (~/.netpy, ~/.cache/netpy), the bundled Java\n# (${BASEDIR}/jdk), '
         '-J-Xmx4g, -J-Dnetbeans.python.lsp.dir, -J-Dnetbeans.projects.dir,\n# -J-Daicoder.store.dir and -J-Djavafx.cachedir. The archive\'s own file is netbeans.conf.orig.\n') + s
    conf.write_text(s)


JARS_LOCK = REPO / 'config' / 'bundled-jars.lock'


def jar_hashes(cdir: Path) -> list:
    """['<sha256>  modules/ext/...jar'] for every jar the plugins bundle, sorted by path."""
    ext = cdir / 'modules' / 'ext'
    return ['%s  %s' % (pins.digest(j), j.relative_to(cdir).as_posix())
            for j in sorted(ext.rglob('*.jar'), key=lambda j: j.relative_to(cdir).as_posix())]


def check_jars(cdir: Path, lock: Path = JARS_LOCK) -> int:
    """Refuse, loudly, unless the bundled jars are exactly those of config/bundled-jars.lock, byte for byte."""
    want = [l for l in lock.read_text().splitlines() if l.strip() and not l.startswith('#')]
    have = jar_hashes(cdir)
    if have != want:
        gone, new = sorted(set(want) - set(have)), sorted(set(have) - set(want))
        raise SystemExit('refused: the bundled jars differ from %s\n  locked, not found:\n    %s\n  found, not locked:\n    %s\n'
                         'If the change is meant, run netpy-build lock-jars, review the lock and commit it.'
                         % (lock.name, '\n    '.join(gone) or '-', '\n    '.join(new) or '-'))
    return len(have)


def switch_on(app: Path, codenames: set) -> list:
    """Features on Demand ships, for each module of a feature, an override in ergonomics/config/Modules that holds
    it off (enabled=false) until the feature is activated. For each module in codenames that has one, remove the
    override and its line in the ergonomics module's update_tracking record, so the module's own config/Modules
    entry (enabled=true) holds, as activating the feature would. Returns the modules switched on."""
    erg = app / 'ergonomics'
    track = erg / 'update_tracking' / 'org-netbeans-modules-ide-ergonomics.xml'
    if not track.exists():
        return []
    text, done = track.read_text(), []
    for f in sorted((erg / 'config' / 'Modules').glob('*.xml')):
        x = f.read_text()
        m = re.search(r'<module name="([^"]+)"', x)
        if not (m and m.group(1) in codenames and re.search(r'name="enabled">false<', x)):
            continue
        rel = 'config/Modules/' + f.name
        text, n = re.subn(r'\n[ \t]*<file crc="\d+" name="%s"/>' % re.escape(rel), '', text)
        if n != 1:
            raise SystemExit('refused: the ergonomics module does not track %s exactly once' % rel)
        f.unlink()
        done.append(m.group(1))
    if done:
        note = ('<!-- %sremoved the Features on Demand overrides (config/Modules) of %s, to switch them on. -->\n'
                % (CHANGED[2:], ', '.join(sorted(done))))
        head, sep, rest = text.partition('?>\n')
        text = head + sep + note + rest if sep else note + text
    track.write_text(text)
    return done


def licence_text(info: str) -> str:
    """The licence text an nbm carries in Info/info.xml (the only place it is; the module jars hold none)."""
    m = re.search(r'<license\b[^>]*>(.*?)</license>', info, re.S)
    if not m or not m.group(1).strip():
        raise SystemExit('refused: a plugin carries no licence text in Info/info.xml')
    return html.unescape(m.group(1)).strip() + '\n'


def add_plugin(cdir: Path, nbm: Path) -> tuple:
    zp = zipfile.ZipFile(nbm)
    info = zp.read('Info/info.xml').decode('utf-8', 'replace')
    codename = re.search(r'OpenIDE-Module="([^"]+)"', info).group(1)
    spec = re.search(r'OpenIDE-Module-Specification-Version="([^"]+)"', info).group(1)
    lic = cdir / 'licenses'
    lic.mkdir(exist_ok=True)
    (lic / (codename.split('/')[0] + '.txt')).write_text(licence_text(info))
    lines = []
    entries = [i for i in zp.infolist() if i.filename.startswith('netbeans/') and not i.is_dir()]
    for i in entries:
        rel = i.filename[len('netbeans/'):]
        dst = cdir / rel
        if dst.exists():
            raise SystemExit('refused: two plugins hold the same file: ' + rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        data = zp.read(i)
        dst.write_bytes(data)
        lines.append('        <file crc="%d" name="%s"/>' % (zlib.crc32(data) & 0xffffffff, rel))
    dash = codename.split('/')[0].replace('.', '-')
    (cdir / 'update_tracking' / (dash + '.xml')).write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n<module codename="%s">\n'
        '    <module_version install_time="%d" last="true" origin="installer" specification_version="%s">\n'
        '%s\n    </module_version>\n</module>\n' % (codename, int(time.time() * 1000), spec, '\n'.join(lines)))
    return nbm.name, codename, spec, pins.digest(nbm), len(entries)


def plugin_licences(cluster: Path, pin: dict) -> None:
    """Retain unchanged licence and NOTICE entries from each verified bundled library."""
    for library in pin.get('libraries', []):
        jar = cluster / library['file']
        pins.check(library, jar)
        with zipfile.ZipFile(jar) as z:
            for entry, name in library['texts'].items():
                if Path(name).name != name:
                    raise SystemExit('refused: unsafe licence filename: ' + name)
                data = z.read(entry)
                if not data.strip():
                    raise SystemExit('refused: empty library licence: ' + entry)
                dest = cluster / 'licenses' / name
                if dest.exists():
                    raise SystemExit('refused: duplicate library licence: ' + name)
                dest.write_bytes(data)


def resolve_plugins(cache: Path, plugdir: Path, p: dict = None) -> list:
    """The same validated built, nb-javac and publisher inputs for planning and assembly."""
    p = pins.load() if p is None else p
    inputs = sorted(plugdir.glob('*.nbm')) + [cache / p['nbjavac']['file']]
    inputs += [cache / pin['file'] for pin in p.get('downloaded_plugins', [])]
    plugin_records(cache, p, inputs)
    return inputs


def plugin_records(cache: Path, p: dict, plugins: list) -> dict:
    """Validate exactly the source builds, nb-javac and pinned publisher NBMs, without inventing build records."""
    out, seen, paths = {}, set(), set()
    nbjavac = (cache / p['nbjavac']['file']).resolve()
    by_name = {pl['name']: pl for pl in p['plugins']}
    downloads = {(cache / pl['file']).resolve(): pl for pl in p.get('downloaded_plugins', [])}
    if len(downloads) != len(p.get('downloaded_plugins', [])):
        raise SystemExit('refused: duplicate pinned download path')
    for n in plugins:
        n = Path(n)
        resolved = n.resolve()
        if resolved in paths:
            raise SystemExit('refused: duplicate plugin input: ' + n.name)
        paths.add(resolved)
        if not n.is_file():
            raise SystemExit('refused: missing plugin input: ' + n.name)
        if resolved in downloads:
            pin = downloads[resolved]
            pins.check(pin, n)
            if n.name != pin['file']:
                raise SystemExit('refused: downloaded plugin filename differs from pin: ' + n.name)
            with zipfile.ZipFile(n) as z:
                info = z.read('Info/info.xml').decode('utf-8')
            fields = {'module': 'OpenIDE-Module', 'name': 'OpenIDE-Module-Name', 'version': 'OpenIDE-Module-Specification-Version'}
            for key, attr in fields.items():
                found = re.findall(r'\b%s="([^"]+)"' % attr, info)
                if found != [pin[key]]:
                    raise SystemExit('refused: downloaded plugin %s differs from pin: %s' % (key, n.name))
            if pin['name'] in seen or pin['name'] in by_name or pin['name'] == 'nbjavac':
                raise SystemExit('refused: duplicate plugin name: ' + pin['name'])
            seen.add(pin['name'])
            out[str(n)] = dict(pin, kind='download')
            continue
        if n.resolve() == nbjavac:
            pins.check(p['nbjavac'], n)
            out[str(n)] = None
            seen.add('nbjavac')
            continue
        rec_file = Path(str(n) + '.json')
        if not rec_file.is_file():
            raise SystemExit('refused: %s has no build record (%s); build it with netpy-build plugins' % (n.name, rec_file.name))
        rec = json.loads(rec_file.read_text())
        pin = by_name.get(rec.get('name'))
        if pin is None or rec.get('repo') != pin['repo'] or rec.get('commit') != pin['commit']:
            raise SystemExit('refused: the build record of %s does not match pins.json' % n.name)
        if rec.get('sha256') != pins.digest(n):
            raise SystemExit('refused: %s is not the file its build record names' % n.name)
        if Path(pin['nbm']).name != n.name or rec['name'] in seen:
            raise SystemExit('refused: %s is not the one nbm pins.json names for %s' % (n.name, rec['name']))
        seen.add(rec['name'])
        out[str(n)] = rec
    missing = sorted((set(by_name) | {'nbjavac'} | {pl['name'] for pl in downloads.values()}) - seen)
    if missing:
        raise SystemExit('refused: no nbm for: ' + ', '.join(missing))
    return out


def assemble(cache: Path, keep_file: Path, outdir: Path, plugins: list) -> Path:
    """plugins: the .nbm files; each built plugin has its build record (fetch.py) beside it as <nbm>.json."""
    p = pins.load()
    version = p['netpy']['version']
    if outdir.exists():
        raise SystemExit('refused: %s exists' % outdir)
    for key in ('netbeans', 'jdk', 'nbjavac'):
        pins.check(p[key], cache / p[key]['file'])
    for pin in p.get('downloaded_metadata', []):
        pins.check(pin, cache / pin['file'])
    print('downloads match pins.json')
    zip_path = cache / p['netbeans']['file']
    top = outdir / ('netpy-' + version)
    top.mkdir(parents=True)
    subprocess.run(['unzip', '-q', str(zip_path), '-d', str(outdir)], check=True)
    app = top / 'app'
    (outdir / 'netbeans').rename(app)

    keep = set(l.strip() for l in keep_file.read_text().splitlines() if l.strip())
    mods = archive.load(zip_path)
    missing = sorted(keep - set(mods))
    if missing:
        raise SystemExit('refused: the plan keeps modules the archive does not hold: ' + ', '.join(missing))

    def files_of(c):
        i = mods[c]
        return i['files'] if i['tracking'] else [f for f in (i['path'], i['conf']) if f]

    protected = set(f for c in keep for f in files_of(c))
    removed = 0
    for c in sorted(set(mods) - keep):
        for f in files_of(c):
            if f in protected:
                continue
            q = app / f
            if q.is_symlink() or q.is_file():
                q.unlink()
                removed += 1
    kept_clusters = set(mods[c]['cluster'] for c in keep)
    gone = []
    for d in sorted(app.iterdir()):
        if d.is_dir() and (d / 'update_tracking').exists() and d.name not in kept_clusters:
            shutil.rmtree(d)
            gone.append(d.name)
    for d in sorted((x for x in app.rglob('*') if x.is_dir()), key=lambda x: len(x.parts), reverse=True):
        if not any(d.iterdir()):
            d.rmdir()
    print('modules kept %d; files removed %d; clusters removed whole: %s' % (len(keep), removed, ', '.join(gone) or 'none'))

    on_file = keep_file.with_name('on-modules.txt')
    if not on_file.exists():
        raise SystemExit('refused: no %s; run the plan step first' % on_file)
    switched = switch_on(app, set(on_file.read_text().split()))
    print('switched on (Features on Demand held them off): %d: %s' % (len(switched), ' '.join(sorted(switched))))
    configure(app / 'etc' / 'netbeans.conf')
    for jar, (entry, values) in branding(version).items():
        rebrand_jar(app / jar, entry, values)
    print('netbeans.conf set; name NetPy %s, window class %s' % (version, WINDOW_CLASS))

    unpack = top / '.jdk-unpack'
    with tarfile.open(cache / p['jdk']['file']) as t:
        for m in t.getmembers():
            if not (m.name + '/').startswith(p['jdk']['dir'] + '/'):
                raise SystemExit('refused: unexpected entry in the JDK archive: ' + m.name)
        t.extractall(unpack, filter='tar')
    (unpack / p['jdk']['dir']).rename(app / 'jdk')
    unpack.rmdir()

    cdir = app / CLUSTER
    (cdir / 'update_tracking').mkdir(parents=True)
    records = plugin_records(cache, p, plugins)
    rows = [add_plugin(cdir, Path(n)) for n in plugins]
    for r in rows:
        print('plugin %s: %s %s' % r[:3])
    for nbm, row in zip(plugins, rows):
        record = records[str(nbm)]
        if record is not None and record.get('kind') == 'download':
            plugin_licences(cdir, record)
        if record is not None and record.get('name') == 'NetPy-Markdown':
            plugin_branding(cdir, row[1], {'OpenIDE-Module-Display-Category': 'Base IDE'})
    clusters = app / 'etc' / 'netbeans.clusters'
    s = clusters.read_text()
    if not re.search(r'^%s$' % CLUSTER, s, re.M):
        clusters.write_text(s + ('' if s.endswith('\n') else '\n') + CHANGED + "added the cluster of NetPy's plugins.\n%s\n" % CLUSTER)
    for d in app.iterdir():
        if (d / 'update_tracking').is_dir():
            (d / '.lastModified').touch()

    print('bundled jars match config/bundled-jars.lock: %d' % check_jars(cdir))
    shutil.copy2(REPO / 'pins.json', cdir / 'pins.json')
    from . import thirdparty
    n_libs = thirdparty.write(cdir, cache / 'm2', cdir / 'THIRD-PARTY.txt')
    print('licence texts: %d; bundled libraries listed: %d' % (len(list((cdir / 'licenses').iterdir())), n_libs))
    for f in ('README.md', 'LICENSE', 'NOTICE'):
        shutil.copy2(REPO / f, top / f)
    with open(top / 'NOTICE', 'a') as f:
        f.write('\nThe exact sources of this package (from pins.json)\n')
        for key in ('netbeans', 'jdk', 'nbjavac'):
            f.write('  %s: %s\n' % (p[key]['file'], p[key]['url']))
        for pl in p['plugins']:
            f.write('  %s: %s commit %s (branch %s; tag netpy-%s)\n' % (pl['name'], pl['repo'], pl['commit'], pl['branch'], version))
        for pl in p.get('downloaded_plugins', []):
            f.write('  %s %s: %s sha256 %s (unmodified publisher download)\n' % (pl['name'], pl['version'], pl['url'], pl['sha256']))
        f.write('  NetPy itself: https://github.com/nooksee/NetPy (tag v%s)\n' % version)
    for f in ('install.sh', 'uninstall.sh'):
        shutil.copy2(REPO / 'installer' / f, top / f)
    (top / 'share').mkdir()
    for f in ('netpy.svg',):
        shutil.copy2(REPO / 'installer' / f, top / 'share' / f)
    shutil.copy2(Path(__file__).with_name('running.py'), top / 'share' / 'nbrunning.py')
    shutil.copy2(Path(__file__).with_name('guard.py'), top / 'share' / 'nbguard.py')
    shutil.copytree(REPO / 'defaults', top / 'defaults')
    (top / 'VERSION').write_text(version + '\n')
    # what the uninstaller may remove: every top-level name of the app, and the icon the installer adds
    names = sorted([d.name for d in app.iterdir()] + ['netpy.svg'])
    if any(c.isspace() for n in names for c in n):
        raise SystemExit('refused: a top-level name of the app holds a space: %s' % names)
    (cdir / 'TOP-LEVEL.txt').write_text('\n'.join(names) + '\n')
    with open(cdir / 'BUILD.txt', 'w') as f:
        f.write('NetPy %s, assembled %s\n' % (version, utc()))
        for key in ('netbeans', 'jdk', 'nbjavac'):
            algo = 'sha512' if 'sha512' in p[key] else 'sha256'
            f.write('%s %s %s %s\n' % (key, p[key]['file'], algo, p[key][algo]))
        f.write('plan %s sha256 %s (%d modules)\n' % (keep_file.name, pins.digest(keep_file), len(keep)))
        for nbm, r in zip(plugins, rows):
            m = records[str(nbm)]
            if m is None:
                f.write('plugin %s %s %s sha256 %s (pinned download, checked against pins.json)\n' % (r[1], r[2], r[0], r[3]))
            elif m.get('kind') == 'download':
                f.write('plugin %s %s %s sha256 %s upstream download %s; source %s\n'
                        % (r[1], r[2], r[0], r[3], m['url'], m.get('source', 'named in pins.json')))
            else:
                f.write('plugin %s %s %s sha256 %s built from %s commit %s; tests: %s\n'
                        % (r[1], r[2], r[0], r[3], m['repo'], m['commit'], m['tests']))
    return top
