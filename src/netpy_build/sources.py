"""The corresponding source of every copyleft part a NetPy package ships, published with each binary release.

pins.json "sources" names each source archive by URL and sha256, and says which shipped parts it covers
("covers") and under which licence. `netpy-build sources` downloads each one into the cache (if absent), checks it
against its pin, and lays the release's source set out in DIST/netpy-<version>-sources/ with SOURCES.txt, which
names, for each shipped part, the file that holds its source, and packs that set as one tar (the release asset). The binary release is published together with that
set, so the GPL-2.0 (with the Classpath Exception), LGPL and EPL parts come with their source and need no written
offer.
"""
import shutil
import subprocess
from pathlib import Path

from . import fetch, pins


def collect(cache: Path, dist: Path, version: str) -> Path:
    p = pins.load()
    entries = p.get('sources') or []
    if not entries:
        raise SystemExit('refused: pins.json names no sources')
    store = cache / 'sources'
    store.mkdir(parents=True, exist_ok=True)
    out = dist / ('netpy-%s-sources' % version)
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    lines = ['The corresponding source of the copyleft parts of NetPy %s, published with its binary release.' % version,
             'Each file is checked against its sha256 in pins.json ("sources") when the release is made.', '']
    for e in entries:
        f = store / e['file']
        if not f.exists():
            print('downloading %s' % e['file'], flush=True)
            fetch.download(e['url'], f)
        pins.check(e, f)
        shutil.copy2(f, out / e['file'])
        lines += ['%s' % e['file'], '  covers:  %s' % e['covers'], '  licence: %s' % e['license'],
                  '  from:    %s' % e['url'], '  sha256:  %s' % e['sha256'], '']
    (out / 'SOURCES.txt').write_text('\n'.join(lines))
    total = sum(x.stat().st_size for x in out.iterdir())
    # one release asset, so every file keeps its name (a release may rename an asset holding '+')
    tar = dist / (out.name + '.tar')
    subprocess.run(['tar', '--owner=0', '--group=0', '--numeric-owner', '--sort=name', '-C', str(dist), '-cf', str(tar),
                    out.name], check=True)
    (dist / (tar.name + '.sha256')).write_text('%s  %s\n' % (pins.digest(tar), tar.name))
    print('sources: %d archives, %.1f MB, in %s and %s' % (len(entries), total / 1e6, out, tar.name))
    return out
