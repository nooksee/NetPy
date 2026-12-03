"""Where NetPy's settings and cache are on disk, links followed, so that installing or removing the app never takes
them with it. A package ships this file as share/nbguard.py, and an install keeps it as netpy/nbguard.py. The
installer and the uninstaller run it as the account whose home it reads, never as root.

  nbguard.py install PREFIX HOME          exit 3, saying why, when PREFIX is, holds or lies inside one of them, when
                                          one of them cannot be used (it, or a folder on the way to it such as
                                          ~/.cache, is a link that leads nowhere, not a folder, or cannot be searched),
                                          or when the cache and the settings overlap (the installer empties the cache)
  nbguard.py remove PREFIX HOME NAME...   exit 3, saying why, when the settings lie inside PREFIX/NAME for a NAME
  nbguard.py links HOME                   exit 3, naming them, when the settings or the cache involve any link

Any of them exits 3 (install, remove) or 4 (links), saying why, when the settings could not be checked: when they
lead to the home folder or one that holds it, hold more than MAX_ENTRIES entries, or hold a folder that cannot be
read.

The places: ~/.netpy and ~/.cache/netpy and the 32 folder inside each (the one NetBeans uses), as named and where
each leads; and where every link inside the settings leads. A link inside the settings is named, and its target is
not searched further, so a link to / there costs nothing. os.path.realpath returns on a link loop, where some
realpath commands never do.
"""
import errno
import os
import sys

ROOTS = (('settings', '.netpy'), ('settings', '.netpy/32'), ('cache', '.cache/netpy'), ('cache', '.cache/netpy/32'))
MAX_ENTRIES = 200000   # a settings folder holds hundreds; this many means it leads somewhere else entirely


class Unchecked(Exception):
    """The settings could not be checked; the text says why."""


def within(a: str, b: str) -> bool:
    """a is b or lies inside b (both absolute and normal)."""
    return a == b or a.startswith(b.rstrip('/') + '/')


def roots(home: str):
    """(kind, as named, where it leads) for each root."""
    for kind, rel in ROOTS:
        named = os.path.normpath(os.path.join(home, rel))
        yield kind, named, os.path.realpath(named)


def unusable(home: str):
    """'<named> is ...' for the first settings or cache folder NetPy could not use, or None. Each folder on the way
    from the home folder to it counts as well (~/.cache for ~/.cache/netpy): where one of them is there, it must be
    a folder that can be searched. One that is not there yet is no problem; NetPy makes it."""
    for kind, named, real in roots(home):
        parts = os.path.relpath(named, os.path.normpath(home)).split(os.sep)
        for i in range(1, len(parts) + 1):
            p = os.path.join(os.path.normpath(home), *parts[:i])
            try:
                os.lstat(p)
            except FileNotFoundError:
                break
            except OSError as e:
                if e.errno == errno.EACCES:   # the folder above p, checked a step before, cannot be searched
                    return "%s cannot be searched (%s), on the way to NetPy's %s folder %s" % (
                        os.path.dirname(p), e.strerror, kind, named)
                return "NetPy's %s folder %s could not be reached (%s: %s)" % (kind, named, p, e.strerror)
            if os.path.isdir(p):
                continue
            where = '' if p == named else ' (on the way to NetPy\'s %s folder %s)' % (kind, named)
            if os.path.islink(p) and not os.path.exists(p):
                if p == named:
                    return "NetPy's %s folder %s is a link that leads nowhere, or loops (%s)" % (
                        kind, named, os.readlink(p))
                return "%s is a link that leads nowhere, or loops (%s)%s" % (p, os.readlink(p), where)
            if p == named:
                return "NetPy's %s folder %s is not a folder" % (kind, named)
            return '%s is not a folder%s' % (p, where)
    return None


def _raise(err):
    raise Unchecked('part of NetPy\'s settings could not be read (%s), so the links in it could not be checked'
                    % (getattr(err, 'filename', None) or err))


def settings_links(home: str):
    """(link, where it leads) for every link inside the settings, the settings' own folders included."""
    out, walked, count = [], set(), 0
    home_real = os.path.realpath(home)
    for kind, named, real in roots(home):
        if kind != 'settings':
            continue
        if os.path.islink(named):
            out.append((named, real))
        if any(within(real, w) for w in walked) or not os.path.isdir(real):
            continue
        if within(home_real, real):
            raise Unchecked("NetPy's settings folder %s leads to %s, which is your home folder or holds it, so "
                            "the links in it could not be checked" % (named, real))
        walked.add(real)
        for d, dirs, files in os.walk(real, onerror=_raise):   # links are not followed: each is named, with where it leads
            count += len(dirs) + len(files)
            if count > MAX_ENTRIES:
                raise Unchecked("NetPy's settings folder %s (%s) holds more than %d entries, too many to check for "
                                "links; does it lead where it is meant to?" % (named, real, MAX_ENTRIES))
            for n in dirs + files:
                p = os.path.join(d, n)
                if os.path.islink(p):
                    # named as the user knows it: under ~/.netpy, not under where ~/.netpy leads
                    out.append((os.path.join(named, os.path.relpath(p, real)), os.path.realpath(p)))
    return out


def install_problem(prefix: str, home: str):
    prefix = os.path.realpath(prefix)
    for kind, named, real in roots(home):
        for place in dict.fromkeys((named, real)):
            if within(prefix, place):
                return 'refused: %s %s NetPy\'s %s folder (%s)' % (
                    prefix, 'is' if prefix == place else 'is inside', kind, place)
            if os.path.lexists(place) and within(place, prefix):
                return 'refused: %s holds NetPy\'s %s folder (%s)' % (prefix, kind, place)
    why = unusable(home)
    if why:
        return 'refused: %s; fix it, or mount what it leads to, first. Nothing was changed.' % why
    settings = [(named, real) for kind, named, real in roots(home) if kind == 'settings' and os.path.exists(real)]
    caches = [(named, real) for kind, named, real in roots(home) if kind == 'cache' and os.path.exists(real)]
    for cn, c in caches:
        for sn, s in settings:
            if within(c, s) or within(s, c):
                return ('refused: NetPy\'s cache folder %s (%s) and its settings folder %s (%s) overlap; the '
                        'installer empties the cache, which would take settings with it. Nothing was changed.'
                        % (cn, c, sn, s))
    try:
        links = settings_links(home)
    except Unchecked as e:
        return 'refused: %s. Nothing was changed.' % e
    for link, real in links:
        if os.path.exists(real) and within(real, prefix):
            return 'refused: your NetPy settings hold a link, %s, into %s (%s)' % (link, prefix, real)
        for cn, c in caches:
            if os.path.exists(real) and within(real, c):
                return ('refused: your NetPy settings hold a link, %s, into NetPy\'s cache folder %s (%s), which '
                        'the installer empties. Nothing was changed.' % (link, cn, real))
    return None


def remove_problem(prefix: str, home: str, names):
    prefix = os.path.realpath(prefix)
    places = [real for kind, named, real in roots(home) if kind == 'settings' and os.path.exists(real)]
    places += [real for link, real in settings_links(home) if os.path.exists(real)]
    for place in places:
        for n in names:
            if within(place, os.path.join(prefix, n)):
                return ('your NetPy settings lead into %s (%s), which this would remove; move them out first. '
                        'Nothing removed.' % (os.path.join(prefix, n), place))
    return None


def links(home: str):
    found = [named for kind, named, real in roots(home) if kind == 'cache' and os.path.islink(named)]
    return found + [link for link, real in settings_links(home)]


def say(text: str):
    """One line on stdout, as bytes: a path that is not UTF-8 is printed as it is, in any locale."""
    sys.stdout.buffer.write(os.fsencode(text + '\n'))
    sys.stdout.flush()


def main(argv) -> int:
    try:
        if len(argv) >= 3 and argv[0] == 'install':
            why = install_problem(argv[1], argv[2])
        elif len(argv) >= 3 and argv[0] == 'remove':
            why = remove_problem(argv[1], argv[2], argv[3:])
        elif len(argv) == 2 and argv[0] == 'links':
            found = links(argv[1])
            why = ' '.join(found) if found else None
        else:
            print('usage: nbguard.py install PREFIX HOME | remove PREFIX HOME NAME... | links HOME',
                  file=sys.stderr)
            return 2
    except Unchecked as e:
        if argv[0] == 'remove':
            say('%s. Nothing removed.' % e)
        else:
            say(str(e))
            return 4
        return 3
    if why:
        say(why)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
