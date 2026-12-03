#!/usr/bin/env bash
# NetPy installer, for Ubuntu 26.04 and later on x86_64.
#
#   ./install.sh [--prefix DIR] [--replace] [--remove-old-aicoder-hook]
#   sudo /usr/local/src/netpy-<version>/install.sh --prefix /opt/netpy [--replace] [--remove-old-aicoder-hook]
#
#   --prefix DIR   the NetPy folder itself (default: ~/.local/share/netpy). It must not exist yet, unless it
#                  holds an earlier NetPy and --replace is given.
#   --replace      move an earlier NetPy at DIR aside (to DIR.old-<time>) instead of refusing; nothing is
#                  deleted
#   --remove-old-aicoder-hook
#                  remove the hook AI Coder 1.6.8 left in ~/.claude/settings.json (step 0), keeping a dated copy of
#                  the file first; without it the installer refuses while that hook is there
#
# Run as yourself, it needs no root and writes only in your home folder and the prefix. Run through sudo, it
# installs into a folder only root may write, such as /opt/netpy: the app is then root's, and no one else can
# change it. Root runs what is in the package, so through sudo the installer refuses a package that is not root's,
# or that lies where anyone but root may change it: unpack the release as root first, as in
#   sudo tar -xzf netpy-<version>-linux-x64.tar.gz -C /usr/local/src
# Everything in your home folder (steps 0, 3, 4 and 5, and every look into it) is still done as you, never as root.
#
# What it does:
#   0. refuses, before changing anything, while ~/.claude/settings.json holds the hook AI Coder 1.6.8 wrote (an
#      http hook to this machine that answers only while that plugin runs); NetPy's AI Coder never writes it;
#   1. copies the app (NetBeans 32 trimmed, the plugins, its own Java) to the prefix;
#   2. makes the Python plugin's language server there, offline, from the wheels in this package, each checked
#      by its sha256 (pythonlsp/pylsp.lock), with the system's Python 3.14. If that cannot be done it says why,
#      and the plugin makes the server on the first start instead, which needs the network (and, for a prefix
#      only root may write, cannot be done by the plugin);
#   3. if ~/.netpy/32 does not exist yet, starts it from the settings in defaults/. With --replace, it carries
#      the Python plugin's settings forward from the earlier NetPy when ~/.netpy has none of its own;
#   4. empties NetPy's cache (~/.cache/netpy/32), which NetPy rebuilds, so no list of old modules is used;
#   5. adds the launcher entry "NetPy" and the command ~/.local/bin/netpy, unless something that is not
#      NetPy's is there already;
# To remove NetPy: netpy/uninstall.sh inside the install (through sudo for an install root owns).
set -Eeuo pipefail
say() { printf 'NetPy: %s\n' "$*"; }
usage() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; }

PREFIX=
REPLACE=
REMOVE_HOOK=
while [ $# -gt 0 ]; do
  case $1 in
    --prefix) PREFIX=${2:?--prefix needs a folder}; shift 2;;
    --replace) REPLACE=1; shift;;
    --remove-old-aicoder-hook) REMOVE_HOOK=1; shift;;
    -h|--help) usage; exit 0;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2;;
  esac
done

# the system's Python first: a pyenv, conda or uv python3 earlier on PATH is not the one the package is for
if [ -x /usr/bin/python3 ]; then PY=/usr/bin/python3; elif command -v python3 >/dev/null; then PY=$(command -v python3); else
  say "the installer needs python3, which Ubuntu has; install it first (sudo apt install python3)"; exit 2; fi
# the package folder: this script's folder, a relative one taken from the kernel's working folder (bash's cd and
# pwd -P would follow again the links in the path text bash kept, which someone else may have changed since)
HEREPY='import os, sys
try:
    sys.stdout.buffer.write(os.fsencode(os.path.realpath(os.path.dirname(sys.argv[1]) or ".")))
except OSError as e:
    sys.stdout.write(e.strerror or str(e))
    sys.exit(1)'
HERE=$("$PY" -I -c "$HEREPY" "$0") || { say "the folder install.sh is in could not be found ($HERE); start it by its whole path"; exit 2; }
if [ ! -f "$HERE/VERSION" ] || [ ! -d "$HERE/app" ]; then
  say "run install.sh from the extracted release package (netpy-<version>/), not from the source repository"; exit 2
fi
VERSION=$(cat "$HERE/VERSION")
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { say "this package is for Linux on x86_64"; exit 2; }

# who the install is for: yourself, or, through sudo, the account that ran sudo (its home folder, done as it)
ROOTMODE=
UHOME=$HOME
if [ "$(id -u)" = 0 ]; then
  if [ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = root ]; then
    say "as root, run the installer only through sudo from your own account (sudo ./install.sh --prefix /opt/netpy)"; exit 2
  fi
  ME=$SUDO_USER
  UHOME=$(getent passwd "$ME" | cut -d: -f6)
  ROOTMODE=1
  RUNUSER=$(command -v runuser || echo /usr/sbin/runuser)
  export HOME=/root
  umask 022
fi
# a step in the user's home folder, or a look into it: done as that user, never as root
asuser() { if [ -n "$ROOTMODE" ]; then "$RUNUSER" -u "$ME" -- env HOME="$UHOME" "$@"; else "$@"; fi; }
if [ -n "$ROOTMODE" ]; then
  [ -n "$UHOME" ] && asuser test -d "$UHOME" || { say "the home folder of $ME was not found"; exit 2; }
fi
# where a path leads, links followed; a loop is left where it loops (some realpath commands never return on one)
REALPY='import os, sys; sys.stdout.buffer.write(os.fsencode(os.path.realpath(sys.argv[1])))'
# a name made whole as written, from the kernel's working folder for a relative one, and normal ("a/./b/../c" is
# "a/c"; a leading "//" is "/"), or with "asis" only made whole; never looked up. Prints it, or why it could not be
# made, with exit 1.
WHOLEPY='import os, sys
p = os.fsencode(sys.argv[1])
if not p.startswith(b"/"):
    try:
        p = os.path.join(os.getcwdb(), p)
    except OSError as e:
        sys.stdout.write("the working folder could not be found (%s)" % e.strerror)
        sys.exit(1)
if sys.argv[2:] != ["asis"]:
    p = b"/" + os.path.normpath(p).lstrip(b"/")
sys.stdout.buffer.write(p)'
# root's install: every entry root's, and none writable by group or others; a link is never followed (its own
# owner is set, nothing it leads to is touched), whatever the system's chown and chmod do with links
rootown() {
  "$PY" -I - "$1" <<'PYEOF'
import os, stat, sys
top = sys.argv[1]
if os.path.islink(top) or not os.path.isdir(top):
    sys.exit('NetPy: refused: %s is not a folder' % top)
def fix(p):
    os.chown(p, 0, 0, follow_symlinks=False)
    st = os.lstat(p)
    if not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o022:
        os.chmod(p, stat.S_IMODE(st.st_mode) & ~0o022)
def fail(err):
    raise err
fix(top)
for d, dirs, files in os.walk(top, onerror=fail):    # links to folders are listed in dirs and not entered
    for n in dirs + files:
        fix(os.path.join(d, n))
PYEOF
}
# through sudo, root acts only on what no one but root may change. "package": the package folder and everything in
# it are root's and not writable by group or others, and so is every folder above it (one may be sticky, as /tmp
# is, which keeps root's entries root's). "prefix": the prefix, if it is there, and every folder above it that is
# there, the same, none of them sticky. No folder among them has a default access list (ACL). Prints the first
# place that fails, and why.
SAFEPY=$(cat <<'PYEOF'
import errno, os, stat, sys
mode, top = sys.argv[1], sys.argv[2]
def fail(p, why):
    sys.stdout.buffer.write(os.fsencode('%s %s\n' % (p, why)))
    sys.exit(1)
def check(p, st, sticky_ok):
    if st.st_uid != 0:
        fail(p, "is not root's")
    if not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o022 and not (sticky_ok and st.st_mode & stat.S_ISVTX):
        fail(p, 'may be changed by others than root')
    # a default access list (ACL) on a folder gives what root makes in it to whoever it names, whatever the mode
    # bits and the umask say; an access list on the entry itself shows in its group bits, checked above
    if stat.S_ISDIR(st.st_mode):
        try:
            names = os.listxattr(p, follow_symlinks=False)
        except OSError as e:
            if e.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP):
                fail(p, 'could not be checked for an access list (%s)' % e.strerror)
            names = []
        if 'system.posix_acl_default' in names:
            fail(p, 'has a default access list (ACL), which would let others change what root makes in it')
above, p = [], os.path.dirname(top)
while True:
    above.append(p)
    if p == '/':
        break
    p = os.path.dirname(p)
for a in reversed(above):
    if not os.path.lexists(a):
        break
    st = os.lstat(a)
    if not stat.S_ISDIR(st.st_mode):
        fail(a, 'is not a folder')
    check(a, st, mode == 'package')
if os.path.lexists(top):
    st = os.lstat(top)
    if not stat.S_ISDIR(st.st_mode):
        fail(top, 'is not a folder')
    check(top, st, False)
    if mode == 'package':
        def unreadable(err):
            fail(err.filename, 'could not be read')
        for d, dirs, files in os.walk(top, onerror=unreadable):
            for n in dirs + files:
                q = os.path.join(d, n)
                check(q, os.lstat(q), False)
elif mode == 'package':
    fail(top, 'is not there')
PYEOF
)
# through sudo: where the prefix leads as named, every step of the way checked as SAFEPY checks a folder above the
# prefix (root's, not writable by others, no default access list), and every link on the way root's, in a folder
# only root may change; so no one but root has a say in where it leads. A part not there yet ends the walk (root
# makes it). Prints where it leads, or the first place that fails, and why.
NAMEDPY=$(cat <<'PYEOF'
import errno, os, stat, sys
def fail(p, why):
    sys.stdout.buffer.write(os.fsencode('%s %s' % (p, why)))
    sys.exit(1)
def check_folder(p, st):
    if st.st_uid != 0:
        fail(p, "is not root's")
    if st.st_mode & 0o022:
        fail(p, 'may be changed by others than root')
    try:
        names = os.listxattr(p, follow_symlinks=False)
    except OSError as e:
        if e.errno not in (errno.ENOTSUP, errno.EOPNOTSUPP):
            fail(p, 'could not be checked for an access list (%s)' % e.strerror)
        names = []
    if 'system.posix_acl_default' in names:
        fail(p, 'has a default access list (ACL), which would let others change what root makes in it')
parts = [x for x in sys.argv[1].split('/') if x]
cur, hops = '/', 0
check_folder('/', os.lstat('/'))
while parts:
    n = parts.pop(0)
    if n == '.':
        continue
    if n == '..':
        cur = os.path.dirname(cur)   # cur holds no link, so its parent as written is its parent on disk
        continue
    nxt = os.path.join(cur, n)
    try:
        st = os.lstat(nxt)
    except FileNotFoundError:
        rest = [n] + parts
        if '..' in rest:
            fail(nxt, 'is not there, and the name goes on past it with ..')
        cur = os.path.join(cur, *[x for x in rest if x != '.'])
        break
    except OSError as e:
        fail(nxt, 'could not be checked (%s)' % e.strerror)
    if stat.S_ISLNK(st.st_mode):
        if st.st_uid != 0:
            fail(nxt, "is a link that is not root's")
        hops += 1
        if hops > 40:
            fail(nxt, 'leads through too many links, or loops')
        target = os.readlink(nxt)
        if target.startswith('/'):
            cur = '/'
        parts = [x for x in target.split('/') if x] + parts
        continue
    if not stat.S_ISDIR(st.st_mode):
        if parts:
            fail(nxt, 'is not a folder')
        cur = nxt   # the prefix itself is a file: refused further on
        break
    check_folder(nxt, st)
    cur = nxt
sys.stdout.buffer.write(os.fsencode(cur))
PYEOF
)

DATA_HOME=${XDG_DATA_HOME:-$UHOME/.local/share}
[ -z "$ROOTMODE" ] || DATA_HOME=$UHOME/.local/share
[ -n "$PREFIX" ] || PREFIX=$DATA_HOME/netpy
case $PREFIX in "~") PREFIX=$UHOME;; "~/"*) PREFIX=$UHOME/${PREFIX#"~/"};; esac
# characters that NetBeans' launcher (eval, a ':'-joined class path) or a launcher entry cannot carry
case $PREFIX in *$'\n'*|*$'\t'*|*:*|*'"'*|*'$'*|*'`'*|*'\'*|*%*)
  say "refused: the folder name holds a character NetPy cannot start from (a line break, a tab, or one of : \" \$ \` \\ %)"; exit 2;; esac
HOMER=$(asuser "$PY" -I -c "$REALPY" "$UHOME")
DATAR=$(asuser "$PY" -I -c "$REALPY" "$DATA_HOME")
if [ -n "$ROOTMODE" ]; then
  # through sudo, the prefix is taken as named (a relative one from the folder sudo was typed in), and followed
  # through no link but root's: resolved by root with every link followed, a link the user left (in the home
  # folder, say, or in that folder) would decide where root installs
  # the working folder from the kernel: bash's own pwd -P follows again, as root, the links in the path text it kept
  # made whole, not normal: the walk below takes each ".." where it leads on disk
  PREFIX=$("$PY" -I -c "$WHOLEPY" "$PREFIX" asis) || { say "refused: $PREFIX. Nothing was changed."; exit 2; }
  NAMED=$("$PY" -I -c "$WHOLEPY" "$PREFIX")
  case "$NAMED/" in "${UHOME%/}/"*|"$HOMER/"*)
    say "refused: through sudo, install outside your home folder (such as /opt/netpy); inside it, run ./install.sh as yourself"; exit 2;; esac
  if ! WHY=$("$PY" -I -c "$SAFEPY" package "$HERE"); then
    say "refused: through sudo, root runs what is in this package, so it must be root's and lie where only root may change it, and ${WHY:-$HERE could not be checked}. Nothing was changed."
    say "  Unpack the release as root, and run its installer from there:"
    say "  sudo tar -xzf netpy-$VERSION-linux-x64.tar.gz -C /usr/local/src"
    say "  sudo /usr/local/src/netpy-$VERSION/install.sh --prefix $(printf %q "$PREFIX")"
    exit 2
  fi
  if ! asuser test -r "$HERE/share/nbguard.py" || ! asuser test -x "$HERE/defaults/config"; then
    say "refused: $ME may not read this package, and the steps in your home folder are done as $ME; unpack it where $ME may read it, such as /usr/local/src"; exit 2
  fi
  if ! NAMED=$("$PY" -I -c "$NAMEDPY" "$PREFIX"); then
    say "refused: through sudo, install only where root alone may write, and ${NAMED:-$PREFIX could not be checked}. Nothing was changed."; exit 2
  fi
  PREFIX=$NAMED
  # NetPy runs as you: a place you may not reach is refused (the folders root makes on the way are open to all)
  P=$PREFIX; while [ ! -d "$P" ]; do P=$(dirname "$P"); done
  if ! asuser test -x "$P"; then
    say "refused: $ME may not reach $P, and NetPy runs as $ME; install where $ME may read, such as /opt/netpy. Nothing was changed."; exit 2
  fi
else
  PREFIX=$("$PY" -I -c "$REALPY" "$PREFIX")
fi
# a launcher entry holds UTF-8 text only: checked on the name as resolved, so a relative name or a link counts too
if ! "$PY" -I -c 'import os, sys; os.fsencode(sys.argv[1]).decode("utf-8")' "$PREFIX" 2>/dev/null; then
  say "refused: the folder name is not UTF-8 text, which a launcher entry cannot carry. Nothing was changed."; exit 2
fi
# every path is whole from here on: work from /, so that nothing in the folder this was started from (one others
# may write, perhaps) is read by any command below
cd /

# --prefix names the NetPy folder itself; never a shared folder, never the home folder or one above it
case "$HOMER/" in "${PREFIX%/}/"*) say "refused: $PREFIX is your home folder or holds it; --prefix names the NetPy folder itself, such as ~/.local/share/netpy"; exit 2;; esac
for shared in "$HOMER/.local" "$HOMER/.local/share" "$HOMER/.local/bin" "$DATAR" "$HOMER/.config" "$HOMER/.cache" \
              "$HOMER/.netpy" "$HOMER/Desktop" "$HOMER/Documents" "$HOMER/Downloads" "$HOMER/Applications" "$HOMER/Apps" \
              /opt /usr /usr/local /srv /var /tmp; do
  [ "$PREFIX" = "$shared" ] && { say "refused: $PREFIX is a shared folder; --prefix names the NetPy folder itself, such as $shared/netpy"; exit 2; }
done
case "$PREFIX/" in "$HERE/"*) say "refused: $PREFIX is inside this package"; exit 2;; esac
# where root's install goes, and where yours: through sudo, never inside your home folder, only from a package no
# one but root may change, and only where root alone may write; as yourself, only where you may write
if [ -n "$ROOTMODE" ]; then
  case "$PREFIX/" in "$HOMER/"*) say "refused: through sudo, install outside your home folder (such as /opt/netpy); inside it, run ./install.sh as yourself"; exit 2;; esac
  if ! WHY=$("$PY" -I -c "$SAFEPY" prefix "$PREFIX"); then
    say "refused: through sudo, install only where root alone may write, and ${WHY:-$PREFIX could not be checked}. Nothing was changed."; exit 2
  fi
else
  P=$PREFIX; while [ ! -e "$P" ] && [ "$P" != / ]; do P=$(dirname "$P"); done
  W=$P; [ "$P" = "$PREFIX" ] && W=$(dirname "$PREFIX")
  SHUT=
  if [ ! -w "$W" ]; then SHUT=$W; elif [ "$P" = "$PREFIX" ] && [ ! -w "$PREFIX" ]; then SHUT=$PREFIX; fi
  if [ -n "$SHUT" ]; then
    case "$PREFIX/" in
      "$HOMER/"*)
        # root does not install inside a home folder, so sudo is no way out here
        if [ "$SHUT" = "$HOMER" ]; then WHERE="your home folder, $SHUT"; else WHERE="$SHUT, inside your home folder"; fi
        say "refused: you may not write in $WHERE; make it writable for you first, or name with --prefix a folder you may write in. Nothing was changed."
        exit 2;;
    esac
    say "refused: you may not write in $SHUT; to install there for root to own, unpack the release as root and run its installer through sudo:"
    say "  sudo tar -xzf netpy-$VERSION-linux-x64.tar.gz -C /usr/local/src"
    say "  sudo /usr/local/src/netpy-$VERSION/install.sh --prefix $(printf %q "$PREFIX")"
    exit 2
  fi
fi
# NetPy's settings and cache folders, links followed, read as you: the prefix is never one of them, never inside
# one (the cache is emptied below) and never holds one (--replace would move it aside with the app); each of them
# is usable, and the two do not overlap
if ! WHYNOT=$(asuser "$PY" -I "$HERE/share/nbguard.py" install "$PREFIX" "$UHOME"); then
  [ -n "$WHYNOT" ] || WHYNOT="refused: the settings and cache folders of NetPy could not be checked"
  say "$WHYNOT"; exit 2
fi

# what is at PREFIX, looked at by lstat and never through a link: "new" (nothing there, or an empty folder) or
# "earlier" (an earlier NetPy: netpy a real folder, through sudo root's and not writable by group or others, and
# only then netpy/BUILD.txt a plain file); anything else prints why it is not a NetPy install, with exit 1. Nothing
# inside netpy is looked at before netpy has passed.
CLASSPY=$(cat <<'PYEOF'
import os, stat, sys
prefix, rootmode = sys.argv[1], sys.argv[2] == 'root'
def no(why):
    sys.stdout.buffer.write(os.fsencode(why))
    sys.exit(1)
try:
    st = os.lstat(prefix)
    if stat.S_ISLNK(st.st_mode):
        no('it is a link')
    if not stat.S_ISDIR(st.st_mode):
        no('it is not a folder')
    if not os.listdir(prefix):
        print('new')
        sys.exit(0)
    netpy = os.path.join(prefix, 'netpy')
    st = os.lstat(netpy)
    if not stat.S_ISDIR(st.st_mode):
        no('%s is not a folder' % netpy)
    if rootmode and (st.st_uid != 0 or st.st_mode & 0o022):
        no("%s is not root's alone" % netpy)
    st = os.lstat(os.path.join(netpy, 'BUILD.txt'))
    if not stat.S_ISREG(st.st_mode):
        no('%s/BUILD.txt is not a plain file' % netpy)
except FileNotFoundError as e:
    if e.filename == prefix:
        print('new')
        sys.exit(0)
    no('%s is not there' % e.filename)
except OSError as e:
    no('%s could not be looked at (%s)' % (e.filename, e.strerror))
print('earlier')
PYEOF
)
# classified now, before any check and before the hook step: a folder that holds something and is not a NetPy is
# refused here, and nothing is run on it
EARLIER=
if ! KIND=$("$PY" -I -c "$CLASSPY" "$PREFIX" "${ROOTMODE:+root}"); then
  say "refused: $PREFIX exists and is not a NetPy install (${KIND:-it could not be looked at}); --prefix names the NetPy folder itself, which must not exist yet"; exit 2
fi
if [ "$KIND" = earlier ]; then
  [ -n "$REPLACE" ] || { say "an earlier NetPy is in $PREFIX; run again with --replace to move it aside (nothing is deleted)"; exit 2; }
  EARLIER=1
fi

# whether NetPy runs from PREFIX, asked for every prefix not refused above (a fresh one too: a NetPy may still run
# from an install removed under it): through sudo, root asks the kernel what each NetBeans process runs, has open and
# has mapped (by name and by file identity), and follows no path in another program's arguments (one may be a link
# in a home that root must not look into); as you, those paths are followed as well. It answers 10 for none, which
# Python never gives by itself: 0 is "running", and any other answer is "could not be checked". A copy of
# nbrunning.py that is cut short by more than its last line feed never answers 10.
# Returns 0 when none runs, else 3 or 2, with SAID set to why: for "could not be checked", with the one line
# nbrunning.py wrote.
SAID=
running_check() {
  local rc=0 why
  why=$("$PY" -I "$HERE/share/nbrunning.py" "$PREFIX" 2>&1 >/dev/null) || rc=$?
  case $rc in
    10) return 0;;
    0) SAID="NetPy is running from $PREFIX; close it first"; return 3;;
    *) why=${why##*$'\n'}; why=${why//[[:cntrl:]]/?}; why=${why:0:300}
       SAID="whether NetPy is running from $PREFIX could not be checked (${why:-nbrunning.py ended with $rc and said nothing})"
       return 2;;
  esac
}
RC=0; running_check || RC=$?
if [ "$RC" = 3 ]; then say "$SAID"; exit 3; elif [ "$RC" != 0 ]; then say "$SAID; nothing was changed"; exit "$RC"; fi

# 0. a leftover hook of AI Coder 1.6.8 in Claude's shared settings
HOOKPY=$(cat <<'PYEOF'
import json, re, shutil, sys, time
# exactly the shape AI Coder 1.6.8 wrote into Claude's shared settings: a PreToolUse group with matcher "*" holding
# an http hook to this machine at a bare port. "count" prints how many; "remove" keeps a dated copy of the file,
# then drops exactly those hooks (and a group left empty) and prints the copy's name. Nothing else is read out.
mode, path = sys.argv[1], sys.argv[2]
def old(h):
    return (isinstance(h, dict) and h.get('type') == 'http' and isinstance(h.get('url'), str)
            and re.fullmatch(r'http://(127\.0\.0\.1|localhost|\[::1\]):[0-9]+/', h['url']) is not None)
try:
    d = json.load(open(path))
    groups = d.get('hooks', {}).get('PreToolUse', [])
    n = sum(1 for g in groups if isinstance(g, dict) and g.get('matcher') == '*' for h in g.get('hooks', []) if old(h))
except Exception:
    sys.exit(0)
if mode == 'count':
    print(n or '')
elif mode == 'remove' and n:
    copy = '%s.netpy-backup-%s' % (path, time.strftime('%Y%m%d-%H%M%S'))
    shutil.copy2(path, copy)
    kept = []
    for g in groups:
        if isinstance(g, dict) and g.get('matcher') == '*':
            g = dict(g, hooks=[h for h in g.get('hooks', []) if not old(h)])
            if not g['hooks']:
                continue
        kept.append(g)
    d['hooks']['PreToolUse'] = kept
    if not kept:
        del d['hooks']['PreToolUse']
    with open(path + '.netpy-new', 'w') as f:
        json.dump(d, f, indent=2)
        f.write('\n')
    shutil.copymode(path, path + '.netpy-new')
    import os
    os.replace(path + '.netpy-new', path)
    print(copy)
PYEOF
)
CS=$UHOME/.claude/settings.json
COPY=
if asuser test -f "$CS"; then
  N=$(asuser "$PY" -I -c "$HOOKPY" count "$CS" 2>/dev/null || true)
  if [ -n "$N" ] && [ -z "$REMOVE_HOOK" ]; then
    say "refused: ~/.claude/settings.json holds $N PreToolUse hook(s) of the shape AI Coder 1.6.8 wrote (an http hook to this machine). Nothing was changed."
    say "  Remove it yourself from \"hooks\" in that file, or run again with --remove-old-aicoder-hook (a dated copy of the file is kept first)."
    exit 2
  elif [ -n "$N" ]; then
    COPY=$(asuser "$PY" -I -c "$HOOKPY" remove "$CS")
    say "removed $N old AI Coder hook(s) from ~/.claude/settings.json; the file as it was is kept as $COPY"
  fi
fi

STAMP=$(date '+%Y%m%d-%H%M%S')
OLD=

# 1. the app: copied beside the prefix first, so a failed or stopped copy leaves the earlier NetPy in place
INCOMING=$PREFIX.incoming-$STAMP
undo() {
  rm -rf -- "$INCOMING"
  if [ -n "$OLD" ] && [ -d "$OLD" ] && [ ! -e "$PREFIX" ]; then mv -T -- "$OLD" "$PREFIX"; say "put the earlier NetPy back in $PREFIX"; fi
}
trap 'undo; say "stopped; the earlier state is back"; exit 130' INT TERM
# set -E carries this into functions (rootown), so a failure there undoes the copy too
trap 'undo; say "stopped by an error; the earlier state is back"' ERR
mkdir -p -- "$(dirname "$PREFIX")"
cp -a -- "$HERE/app" "$INCOMING"
# the icon and the install's own tools go in with the app, so the install is never without them
cp -p -- "$HERE/share/netpy.svg" "$INCOMING/netpy.svg"
cp -p -- "$HERE/uninstall.sh" "$INCOMING/netpy/uninstall.sh"
cp -p -- "$HERE/share/nbrunning.py" "$INCOMING/netpy/nbrunning.py"
cp -p -- "$HERE/share/nbguard.py" "$INCOMING/netpy/nbguard.py"
# root's install: root's files, which no one else may change
[ -z "$ROOTMODE" ] || rootown "$INCOMING"
if [ -n "$EARLIER" ]; then
  # asked again just before the move: a NetPy started while the app was copied stops it as well. The earlier NetPy
  # is then as it was; the hook step, if it ran, is not undone, and is said
  RC=0; running_check || RC=$?
  if [ "$RC" != 0 ]; then
    undo
    say "$SAID; the earlier NetPy in $PREFIX is as it was"
    [ -z "$COPY" ] || say "the old AI Coder hook was removed from ~/.claude/settings.json all the same; the file as it was is kept as $COPY"
    exit "$RC"
  fi
  OLD=$PREFIX.old-$STAMP
  mv -T -- "$PREFIX" "$OLD"; say "moved the earlier NetPy to $OLD"
elif [ -d "$PREFIX" ]; then
  rmdir -- "$PREFIX"
fi
mv -T -- "$INCOMING" "$PREFIX"
trap - INT TERM ERR
say "installed $VERSION in $PREFIX"

# 2. the Python plugin's language server, offline, every wheel checked by its hash
L=$PREFIX/netpy/pythonlsp
LOGF=$PREFIX/netpy/install-python.log
mkdir -p -- "$L"
for f in schema.json nb_test_runner.py toml_handler.py; do cp -p -- "$HERE/pythonlsp/$f" "$L/$f"; done
WHY=
PIPWHL=("$HERE"/pythonlsp/wheels/pip-*.whl)
if ! "$PY" -I -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 14) else 1)'; then
  WHY="$PY is $("$PY" -V 2>&1), and the packaged server is for Python 3.14"
elif [ ${#PIPWHL[@]} -ne 1 ] || [ ! -f "${PIPWHL[0]}" ]; then
  WHY="the package does not hold exactly one pip wheel"
elif ! "$PY" -I -m venv --without-pip "$L/.venv" >"$LOGF" 2>&1; then
  WHY="$PY -m venv failed (see $LOGF)"
elif ! env PIP_CONFIG_FILE=/dev/null PYTHONNOUSERSITE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 PIP_ROOT_USER_ACTION=ignore \
       "$L/.venv/bin/python" "${PIPWHL[0]}/pip" --isolated install --no-cache-dir --quiet --no-index \
       --find-links "$HERE/pythonlsp/wheels" --require-hashes --no-deps -r "$HERE/pythonlsp/pylsp.lock" >>"$LOGF" 2>&1; then
  WHY="pip could not install the packaged wheels (see $LOGF)"
elif ! "$L/.venv/bin/python" -I -m pylsp --version >>"$LOGF" 2>&1; then
  WHY="the server was installed but does not start (see $LOGF)"
fi
if [ -z "$WHY" ]; then
  say "Python language server ready: $("$L/.venv/bin/python" -I -m pylsp --version 2>&1) on $("$L/.venv/bin/python" -V 2>&1)"
else
  rm -rf -- "$L/.venv"
  say "the Python language server was not made here: $WHY."
  if [ -n "$ROOTMODE" ]; then
    say "NetPy's Python plugin cannot make it in a folder root owns; fix the cause and run the installer again with --replace."
  else
    say "NetPy's Python plugin will make it on the first start instead; that needs the network and the python3-venv package (sudo apt install python3-venv)."
  fi
fi

# 3. the user folder, only when there is none; the Python plugin's settings carried forward from an earlier NetPy
# (OLD is set only for an earlier NetPy that passed the classification above), each file looked at as you
U=$UHOME/.netpy/32
if asuser test -e "$U"; then
  say "kept your existing settings in $U"
else
  asuser mkdir -p -- "$U/config"; asuser cp -a -- "$HERE/defaults/config/." "$U/config/"
  say "started $U from NetPy's default settings"
fi
if [ -n "$OLD" ]; then
  CARRIED=
  for f in settings.json repos.json platforms.json envs.json; do
    if asuser test -f "$OLD/netpy/pythonlsp/$f" && ! asuser test -e "$U/.pythonlsp/$f"; then
      asuser mkdir -p -- "$U/.pythonlsp"; asuser cp -p -- "$OLD/netpy/pythonlsp/$f" "$U/.pythonlsp/$f"; CARRIED="$CARRIED $f"
    fi
  done
  [ -z "$CARRIED" ] || say "carried the Python plugin's settings forward into $U/.pythonlsp:$CARRIED"
fi

# 4. NetPy's cache, rebuilt on the next start; left alone while any NetBeans or NetPy runs
C=$UHOME/.cache/netpy/32
if asuser test -d "$C"; then
  RC=0; "$PY" -I "$HERE/share/nbrunning.py" >/dev/null 2>&1 || RC=$?
  if [ "$RC" = 10 ]; then
    asuser rm -rf -- "$C"; say "emptied NetPy's cache; the next start rebuilds it"
  elif [ "$RC" = 0 ]; then
    say "left NetPy's cache as it is, because a NetBeans or NetPy is running"
  else
    say "left NetPy's cache as it is, because whether a NetBeans or NetPy is running could not be checked"
  fi
fi

# 5. launcher entry and command, never over a file that is not NetPy's
BIN=$UHOME/.local/bin
APPS=$DATA_HOME/applications
asuser mkdir -p -- "$BIN" "$APPS"
WAS=$(asuser readlink -- "$BIN/netpy" 2>/dev/null || true)
if { ! asuser test -e "$BIN/netpy" && ! asuser test -L "$BIN/netpy"; } || [[ $WAS == */bin/netbeans ]]; then
  if [ -n "$WAS" ] && [ "$WAS" != "$PREFIX/bin/netbeans" ] && asuser test -x "$WAS"; then
    say "the command netpy started the NetPy at ${WAS%/bin/netbeans}; it now starts this one"
  fi
  asuser ln -sfn -- "$PREFIX/bin/netbeans" "$BIN/netpy"
else
  say "left $BIN/netpy as it is: it is not NetPy's. Start NetPy with: $PREFIX/bin/netbeans"
fi
D=$APPS/netpy.desktop
# NetPy's entry: one this installer wrote (X-NetPy=true), or the one NetPy 32.1.0 wrote (Name=NetPy, its Exec line),
# or an empty plain file you may write, as a write stopped halfway leaves
if ! asuser test -e "$D" ||
   { ! asuser test -L "$D" && asuser test -f "$D" && ! asuser test -s "$D" && asuser test -w "$D"; } ||
   asuser grep -qx 'X-NetPy=true' "$D" ||
   { asuser grep -qx 'Name=NetPy' "$D" && asuser grep -qx 'Exec=.*/bin/netbeans %F' "$D"; }; then
  asuser "$PY" -I - "$PREFIX" "$D" <<'EOF'
import os, sys
prefix, out = sys.argv[1], sys.argv[2]
def string(s):    # the Desktop Entry spec's escapes for a string value
    return s.replace('\\', '\\\\')
def argument(s):  # one quoted Exec argument: the quoting rule, then the string rule; % doubled
    s = s.replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$').replace('%', '%%')
    return string('"' + s + '"')
lines = ['[Desktop Entry]', 'Type=Application', 'Name=NetPy', 'GenericName=Python IDE',
         'Comment=NetBeans 32 for Python, Maven, markdown and AI coding agents',
         'Exec=%s %%F' % argument(prefix + '/bin/netbeans'), 'Icon=%s' % string(prefix + '/netpy.svg'),
         'Terminal=false', 'Categories=Development;IDE;', 'StartupWMClass=NetPy', 'StartupNotify=true',
         'X-NetPy=true', 'X-NetPy-Prefix=%s' % string(prefix)]
data = ('\n'.join(lines) + '\n').encode('utf-8')   # made before the file is opened, so a failure leaves it as it was
existed, opened = os.path.lexists(out), False
try:
    # never through a link: a link here may lead anywhere you may write
    fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | os.O_CLOEXEC, 0o644)
    opened = True
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
except OSError as e:
    # the launcher entry is the last step: a failure here ends nothing, and the message says what it left
    if not opened:
        what = 'left %s as it is' % out
    elif existed:
        what = 'left %s empty, which the next install writes over' % out   # it was NetPy's own entry
    else:
        try:
            os.unlink(out)
            what = 'made no %s' % out
        except OSError:
            what = 'left %s empty, which the next install writes over' % out
    sys.stdout.buffer.write(os.fsencode('NetPy: %s: it could not be written (%s)\n' % (what, e.strerror)))
EOF
else
  say "left $D as it is: it is not NetPy's"
fi

{ echo "NetPy $VERSION installed $(date -u '+%Y-%m-%dT%H:%M:%SZ') into $PREFIX"
  [ -z "$ROOTMODE" ] || echo "owner: root (installed through sudo for $ME)"
  if [ -z "$WHY" ]; then echo "python server: made offline from pylsp.lock"; else echo "python server: left for the plugin ($WHY)"; fi
  [ -z "$OLD" ] || echo "earlier NetPy moved to $OLD"; } > "$PREFIX/netpy/INSTALL.txt"
# root's install: what steps 1 and 2 added after the copy is root's too
[ -z "$ROOTMODE" ] || rootown "$PREFIX"
case ":$PATH:" in
  *":$BIN:"*) say "done: start NetPy from the applications grid, or with: netpy";;
  *) say "done: start NetPy from the applications grid, or with: $PREFIX/bin/netbeans ($BIN may not be on your PATH yet; it will be after you log in again)";;
esac
