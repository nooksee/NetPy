"""Plan NetPy's module set: the base (config/base-modules.txt) plus everything the plugins need.

A need is a NetBeans module dependency, a Require-Bundle entry, a Requires or Needs token (met by a module that
Provides it), or an OSGi Import-Package that is not optional and that neither the module itself nor the Java 21
runtime (data/jdk21-packages.txt) supplies. What counts as a module is archive.py's rule. Eager modules whose
needs are all inside the set are added too, as a full install would turn them on, until nothing changes.

Beside the planned set (out_file) it writes on-modules.txt: the planned modules that the base list and the plugins
need, followed through needs only (no eager additions), less config/features-off.txt. Features on Demand holds
some of them off in a fresh install; netpy-build assemble switches those on, as activating their feature would.
"""
import re
import zipfile
from collections import Counter
from pathlib import Path

from . import archive
from .paths import DATA


def jdk_packages() -> set:
    return set(l.strip() for l in (DATA / 'jdk21-packages.txt').read_text().splitlines() if l.strip())


def read_base(path) -> list:
    return [l.strip() for l in Path(path).read_text().splitlines() if l.strip() and not l.startswith('#')]


def plugin_fields(nbm) -> tuple:
    info = zipfile.ZipFile(nbm).read('Info/info.xml').decode('utf-8', 'replace')
    attrs = dict(re.findall(r'(OpenIDE-Module[-A-Za-z]*)="([^"]*)"', info))
    hdr = {k: v.replace('&gt;', '>').replace('&lt;', '<').replace('&amp;', '&') for k, v in attrs.items()}
    return hdr.get('OpenIDE-Module', '?'), archive.fields(hdr)


def needed(mods: dict, roots, needs, within: set) -> set:
    """The roots and everything they need, transitively, inside `within`; no eager additions."""
    seen, stack = set(), list(roots)
    while stack:
        c = stack.pop()
        if c in seen or c not in mods or c not in within:
            continue
        seen.add(c)
        stack.extend(needs(mods[c], within, c))
    return seen


def closure(mods: dict, roots, needs) -> set:
    keep, stack = set(), list(roots)
    while True:
        while stack:
            c = stack.pop()
            if c in keep or c not in mods:
                continue
            keep.add(c)
            stack.extend(needs(mods[c], keep, c))
        eager = [c for c, i in mods.items()
                 if c not in keep and i['kind'] == 'eager' and all(d in keep for d in needs(i, keep, c))]
        if not eager:
            return keep
        stack.extend(eager)


def plan(archive_zip, base_file, out_file, plugins, mods=None) -> list:
    """Write the planned set to out_file; return lines of summary."""
    mods = mods if mods is not None else archive.load(archive_zip)
    needs = archive.resolver(mods, jdk_packages())
    base = read_base(base_file)
    unknown = [c for c in base if c not in mods]
    if unknown:
        raise SystemExit('refused: the base names modules the archive does not hold: ' + ', '.join(unknown))
    roots, names, lines = list(base), [], []
    for nbm in plugins:
        name, f = plugin_fields(nbm)
        names.append(name)
        roots += needs(f, set(base))
        outside = [d for d in f['deps'] if d not in mods and d not in names]
        if outside:
            lines.append('%s: needs %s from outside the archive' % (Path(nbm).name, ', '.join(outside)))
    keep = closure(mods, roots, needs)
    Path(out_file).write_text('\n'.join(sorted(keep)) + '\n')
    off_file = Path(base_file).with_name('features-off.txt')
    off = set(read_base(off_file)) if off_file.exists() else set()
    unknown_off = sorted(off - keep)
    if unknown_off:
        raise SystemExit('refused: features-off.txt names modules outside the plan: ' + ', '.join(unknown_off))
    on = needed(mods, roots, needs, keep) - off
    Path(out_file).with_name('on-modules.txt').write_text('\n'.join(sorted(on)) + '\n')
    lines.append('meant to be on: %d (features-off.txt holds %d off)' % (len(on), len(off)))
    lines.append('plugins: ' + ', '.join(names))
    lines.append('base %d; planned %d (%.1f MB of module jars); added to the base %d'
                 % (len(base), len(keep), sum(mods[c]['size'] for c in keep) / 1e6, len(keep - set(base))))
    lines.append('by cluster: %s' % dict(sorted(Counter(mods[c]['cluster'] for c in keep).items())))
    return lines
