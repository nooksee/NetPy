"""The modules of a NetBeans archive, read the way NetBeans itself knows them.

A module is a jar that a cluster's config/Modules/<name>.xml names in its "jar" parameter, or a jar under
a cluster's lib/ or core/ whose manifest carries OpenIDE-Module (the boot modules, which have no
config/Modules entry). Any other jar, even one with OSGi headers (the libraries under modules/ext/, Maven's
own lib/ folder under java/maven/), is a library and never a module: before 2026-12-01 the tools here
counted such jars as modules, and some hid the real module of the same name (Guava, slf4j.api, JNA).

load(path) returns {code name: record}; record keys: cluster, path (cluster-relative jar), conf
(cluster-relative config/Modules path or None), kind (regular, autoload, eager or boot), tracking
(cluster-relative update_tracking path or None), files (what that record lists, cluster-relative,
the record itself included), size, and the dependency fields deps, requires, provides, imports,
exports, public.
"""
import io, os, re, zipfile

SKIP_TOKENS = ('org.openide.modules.os.', 'org.openide.modules.jre', 'org.openide.modules.ModuleFormat')


def clauses(v):
    return [c.strip() for c in re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', v or '') if c.strip()]


def heads(c):
    out = []
    for part in c.split(';'):
        if '=' in part: break
        out.append(part.strip())
    return out


def manifest(data):
    mf = re.sub(r'\r?\n ', '', data.decode('utf-8', 'replace'))
    return dict(l.split(': ', 1) for l in mf.splitlines() if ': ' in l)


def fields(hdr):
    deps = [re.split(r'[ />=;]', d.strip())[0] for d in hdr.get('OpenIDE-Module-Module-Dependencies', '').split(',') if d.strip()]
    deps += [re.split(r'[ ;]', c)[0] for c in clauses(hdr.get('Require-Bundle', ''))]
    req = [r.strip() for r in (hdr.get('OpenIDE-Module-Requires', '') + ',' + hdr.get('OpenIDE-Module-Needs', '')).split(',') if r.strip()]
    prov = [r.strip() for r in hdr.get('OpenIDE-Module-Provides', '').split(',') if r.strip()]
    imports = [p for c in clauses(hdr.get('Import-Package', '')) if not re.search(r'resolution\s*:=\s*"?optional', c) for p in heads(c)]
    exports = [p for c in clauses(hdr.get('Export-Package', '')) for p in heads(c)]
    public = [p.strip().rstrip('*').rstrip('.') for p in hdr.get('OpenIDE-Module-Public-Packages', '').split(',') if p.strip() and p.strip() != '-']
    return dict(deps=deps, requires=req, provides=prov, imports=imports, exports=exports, public=public)


def code_name(hdr):
    c = hdr.get('OpenIDE-Module') or hdr.get('Bundle-SymbolicName')
    return re.split(r'[/;]', c)[0].strip() if c else None


def load(path):
    z = zipfile.ZipFile(path)
    names = set(z.namelist())
    tracking = {}
    for n in names:
        m = re.match(r'netbeans/([^/]+)/(update_tracking/[^/]+\.xml)$', n)
        if not m: continue
        x = z.read(n).decode('utf-8', 'replace')
        cm = re.search(r'<module codename="([^"/]+)', x)
        if cm:
            files = re.findall(r'<file\s+crc="\d+"\s+name="([^"]+)"', x) + [m.group(2)]
            tracking[cm.group(1)] = (m.group(1), m.group(2), files)
    jars = {}   # (cluster, jar) -> (conf, kind)
    for n in names:
        m = re.match(r'netbeans/([^/]+)/(config/Modules/[^/]+\.xml)$', n)
        if not m: continue
        x = z.read(n).decode('utf-8', 'replace')
        j = re.search(r'name="jar">([^<]+)<', x)
        if not j: continue
        kind = 'eager' if re.search(r'name="eager">true<', x) else 'autoload' if re.search(r'name="autoload">true<', x) else 'regular'
        jars[(m.group(1), j.group(1))] = (m.group(2), kind)
    for n in names:
        m = re.match(r'netbeans/([^/]+)/((?:lib|core)/[^/]+\.jar)$', n)
        if m and (m.group(1), m.group(2)) not in jars:
            jars[(m.group(1), m.group(2))] = (None, 'boot?')
    mods = {}
    for (cl, jar), (conf, kind) in sorted(jars.items()):
        n = 'netbeans/%s/%s' % (cl, jar)
        if n not in names: continue
        try: hdr = manifest(zipfile.ZipFile(io.BytesIO(z.read(n))).read('META-INF/MANIFEST.MF'))
        except Exception: continue
        if kind == 'boot?':
            if 'OpenIDE-Module' not in hdr: continue
            kind = 'boot'
        cnb = code_name(hdr)
        if not cnb: continue
        if cnb in mods: raise SystemExit('two modules claim %s: %s and %s' % (cnb, mods[cnb]['path'], cl + '/' + jar))
        t = tracking.get(cnb)
        mods[cnb] = dict(cluster=cl, path=cl + '/' + jar, conf=(cl + '/' + conf) if conf else None, kind=kind,
                         tracking=(t[0] + '/' + t[1]) if t else None,
                         files=[t[0] + '/' + f for f in t[2]] if t else [],
                         size=z.getinfo(n).file_size, **fields(hdr))
    return mods


def resolver(mods, jdk_packages):
    """needs(code name, prefer): the modules that module needs, one choice per alternative, preferring `prefer`."""
    prov, exporter = {}, {}
    for c, i in mods.items():
        for p in i['provides']: prov.setdefault(p, []).append(c)
        for p in i['exports'] + i['public']: exporter.setdefault(p, []).append(c)

    def needs(i, prefer, self_name=None):
        out = list(i['deps'])
        for r in i['requires']:
            if r.startswith(SKIP_TOKENS): continue
            pv = prov.get(r, []); out.extend([p for p in pv if p in prefer][:1] or pv[:1])
        for p in i['imports']:
            if p in i['exports'] or p in jdk_packages: continue
            ex = [e for e in exporter.get(p, []) if e != self_name]
            out.extend([e for e in ex if e in prefer][:1] or ex[:1])
        return [d for d in out if d in mods]
    return needs
