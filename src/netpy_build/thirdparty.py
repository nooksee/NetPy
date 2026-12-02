"""THIRD-PARTY.txt: the libraries the NetPy plugins bundle, each with its Maven coordinates and licence.

A plugin's bundled libraries are the jars under its cluster's modules/ext/. Each jar is identified by its
bytes: the jar in the build's Maven repository with the same sha256 gives its coordinates (group, artifact,
version) from its place there. A jar found nowhere there falls back to the coordinates it names inside itself
(META-INF/maven/.../pom.properties). The licence is read from the artifact's pom, or from its parent poms. A jar
identified neither way, or whose pom names no licence, is listed as such, never guessed.
"""
import hashlib
import re
import zipfile
from pathlib import Path

NS = re.compile(r'\s+xmlns(:\w+)?="[^"]*"')


def coordinates(jar: Path) -> list:
    """[(group, artifact, version)] from the pom.properties files inside a jar."""
    out = []
    try:
        z = zipfile.ZipFile(jar)
    except zipfile.BadZipFile:
        return out
    for n in z.namelist():
        if re.fullmatch(r'META-INF/maven/[^/]+/[^/]+/pom\.properties', n):
            props = dict(l.split('=', 1) for l in z.read(n).decode('utf-8', 'replace').splitlines()
                         if '=' in l and not l.startswith('#'))
            if all(k in props for k in ('groupId', 'artifactId', 'version')):
                out.append((props['groupId'].strip(), props['artifactId'].strip(), props['version'].strip()))
    return out


def pom_path(m2: Path, g: str, a: str, v: str) -> Path:
    return m2.joinpath(*g.split('.'), a, v, '%s-%s.pom' % (a, v))


def licences(m2: Path, g: str, a: str, v: str, depth: int = 0) -> list:
    """The licence names the pom gives, or its parent's (up to five levels); [] when none is found."""
    pom = pom_path(m2, g, a, v)
    if depth > 5 or not pom.is_file():
        return []
    text = NS.sub('', pom.read_text(errors='replace'))
    text = re.sub(r'<!--.*?-->', '', text, flags=re.S)
    block = re.search(r'<licenses>(.*?)</licenses>', text, re.S)
    if block:
        names = [n.strip() for n in re.findall(r'<name>(.*?)</name>', block.group(1), re.S)]
        if names:
            return names
    parent = re.search(r'<parent>(.*?)</parent>', text, re.S)
    if parent:
        f = {k: re.search(r'<%s>(.*?)</%s>' % (k, k), parent.group(1), re.S) for k in ('groupId', 'artifactId', 'version')}
        if all(f.values()):
            return licences(m2, f['groupId'].group(1).strip(), f['artifactId'].group(1).strip(),
                            f['version'].group(1).strip(), depth + 1)
    return []


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def by_bytes(jar: Path, m2: Path, sizes: dict) -> list:
    """[(group, artifact, version)] of the jars in m2 with the same bytes as jar."""
    want, out = None, []
    for cand in sizes.get(jar.stat().st_size, []):
        want = want or sha256(jar)
        if sha256(cand) == want:
            rel = cand.relative_to(m2).parts
            if len(rel) >= 4:
                out.append(('.'.join(rel[:-3]), rel[-3], rel[-2]))
    return sorted(set(out))


def write(cluster: Path, m2: Path, out: Path) -> int:
    """Write the list for every jar under cluster/modules/ext/; return the number of jars listed."""
    sizes = {}
    for j in m2.rglob('*.jar'):
        sizes.setdefault(j.stat().st_size, []).append(j)
    rows = []
    for jar in sorted((cluster / 'modules' / 'ext').rglob('*.jar')):
        rel = jar.relative_to(cluster).as_posix()
        coords = by_bytes(jar, m2, sizes) or coordinates(jar)
        if not coords:
            rows.append('%s\n    coordinates: not named inside the jar; licence: see the plugin that bundles it\n' % rel)
            continue
        for g, a, v in coords:
            names = licences(m2, g, a, v)
            rows.append('%s\n    %s:%s:%s; licence: %s\n' % (rel, g, a, v, '; '.join(names) if names else 'not named in its pom'))
    head = ('The libraries the NetPy plugins bundle (app/netpy/modules/ext/): for each jar, its Maven coordinates (found\n'
            'by matching its bytes in the build\'s Maven repository, else as the jar names them) and the licence its pom\n'
            'names. The plugins\' own licence texts are in licenses/. Written by netpy-build; nothing here is guessed.\n\n')
    out.write_text(head + ''.join(rows))
    return len(rows)
