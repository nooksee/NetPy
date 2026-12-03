#!/usr/bin/env bash
# Remove NetPy.
#
#   uninstall.sh [--prefix DIR] [--purge]
#   sudo /opt/netpy/netpy/uninstall.sh [--purge]      for an install root owns
#
#   --prefix DIR   the NetPy folder (default: the install this script sits in, else ~/.local/share/netpy)
#   --purge        also remove your NetPy settings and cache (~/.netpy, ~/.cache/netpy); a copy of the settings
#                  is kept first, as ~/netpy-settings-<time>.tar.gz. Where either of them is a link, or the
#                  settings hold a link, both are left as they are, and it says so
#
# It removes only what the installer put there: the names the package installs inside DIR (then DIR itself,
# if nothing else is left), the command ~/.local/bin/netpy and the launcher entry when they point at DIR. It
# lists any earlier NetPy that an install with --replace moved aside (DIR.old-<time>), and leaves them. It
# never removes an install that holds your settings, links followed. Through sudo it removes only an install
# root owns, outside your home folder and where only root may write, and only with the uninstall.sh inside that
# install; everything in your home folder, and every look into it, is done as you, never as root.
set -euo pipefail
say() { printf 'NetPy: %s\n' "$*"; }
usage() { awk 'NR > 1 && /^#/ { sub(/^# ?/, ""); print; next } NR > 1 { exit }' "$0"; }

PREFIX=
PURGE=
while [ $# -gt 0 ]; do
  case $1 in
    --prefix) PREFIX=${2:?--prefix needs a folder}; shift 2;;
    --purge) PURGE=1; shift;;
    -h|--help) usage; exit 0;;
    *) echo "unknown option: $1 (see --help)" >&2; exit 2;;
  esac
done
PY=python3; [ -x /usr/bin/python3 ] && PY=/usr/bin/python3
# this script's folder, a relative one taken from the kernel's working folder (bash's cd and pwd -P would follow
# again the links in the path text bash kept, which someone else may have changed since)
HEREPY='import os, sys
try:
    sys.stdout.buffer.write(os.fsencode(os.path.realpath(os.path.dirname(sys.argv[1]) or ".")))
except OSError as e:
    sys.stdout.write(e.strerror or str(e))
    sys.exit(1)'
HERE=$("$PY" -I -c "$HEREPY" "$0") || { say "the folder uninstall.sh is in could not be found ($HERE); start it by its whole path"; exit 2; }

# who the install is for: yourself, or, through sudo, the account that ran sudo (its home folder, done as it)
ROOTMODE=
UHOME=$HOME
if [ "$(id -u)" = 0 ]; then
  if [ -z "${SUDO_USER:-}" ] || [ "$SUDO_USER" = root ]; then
    say "as root, run this only through sudo from your own account"; exit 2
  fi
  ME=$SUDO_USER
  UHOME=$(getent passwd "$ME" | cut -d: -f6)
  ROOTMODE=1
  RUNUSER=$(command -v runuser || echo /usr/sbin/runuser)
  export HOME=/root
fi
# a step in the user's home folder, or a look into it: done as that user, never as root
asuser() { if [ -n "$ROOTMODE" ]; then "$RUNUSER" -u "$ME" -- env HOME="$UHOME" "$@"; else "$@"; fi; }
if [ -n "$ROOTMODE" ]; then
  [ -n "$UHOME" ] && asuser test -d "$UHOME" || { say "the home folder of $ME was not found"; exit 2; }
fi
# where a path leads, links followed; a loop is left where it loops (some realpath commands never return on one)
REALPY='import os, sys; sys.stdout.buffer.write(os.fsencode(os.path.realpath(sys.argv[1])))'
# a name made whole as written, from the kernel's working folder for a relative one, and normal ("a/./b/../c" is
# "a/c"; a leading "//" is "/"); never looked up. Prints it, or why it could not be made, with exit 1.
WHOLEPY='import os, sys
p = os.fsencode(sys.argv[1])
if not p.startswith(b"/"):
    try:
        p = os.path.join(os.getcwdb(), p)
    except OSError as e:
        sys.stdout.write("the working folder could not be found (%s)" % e.strerror)
        sys.exit(1)
sys.stdout.buffer.write(b"/" + os.path.normpath(p).lstrip(b"/"))'

DATA_HOME=${XDG_DATA_HOME:-$UHOME/.local/share}
[ -z "$ROOTMODE" ] || DATA_HOME=$UHOME/.local/share
HOMER=$(asuser "$PY" -I -c "$REALPY" "$UHOME")
# inside an install this script is PREFIX/netpy/uninstall.sh. Through sudo, root takes it by the folder's name alone
# here, and looks at BUILD.txt only once the install has passed root's check below
INST=
if [ "$(basename "$HERE")" = netpy ] && { [ -n "$ROOTMODE" ] || [ -f "$HERE/BUILD.txt" ]; }; then INST=$(dirname "$HERE"); fi
if [ -n "$ROOTMODE" ]; then
  # through sudo, root removes only the install this script is in, and looks up no name typed or found in your home
  # folder: a --prefix is made whole (a relative one from the kernel's working folder) and compared, as written,
  # with that install; it is never followed
  [ -n "$INST" ] || { say "through sudo, run the uninstall.sh inside the install, such as: sudo /opt/netpy/netpy/uninstall.sh; nothing removed"; exit 2; }
  if [ -n "$PREFIX" ]; then
    PREFIX=$("$PY" -I -c "$WHOLEPY" "$PREFIX") || { say "$PREFIX; nothing removed"; exit 2; }
    [ "$PREFIX" = "$INST" ] || { say "through sudo, this uninstall.sh removes only the install it is in, $INST; run it without --prefix; nothing removed"; exit 2; }
  fi
  PREFIX=$INST
else
  [ -n "$PREFIX" ] || PREFIX=${INST:-$DATA_HOME/netpy}
  case $PREFIX in "~") PREFIX=$UHOME;; "~/"*) PREFIX=$UHOME/${PREFIX#"~/"};; esac
  PREFIX=$("$PY" -I -c "$REALPY" "$PREFIX")
fi
# every path is whole from here on: work from /, so that nothing in the folder this was started from (one others
# may write, perhaps) is read by any command below
cd /

# through sudo, root removes only what no one but root may change: the install and everything in it root's and not
# writable by group or others, and so every folder above it. Prints the first place that fails, and why.
SAFEPY=$(cat <<'PYEOF'
import os, stat, sys
top = sys.argv[1]
def fail(p, why):
    sys.stdout.buffer.write(os.fsencode('%s %s\n' % (p, why)))
    sys.exit(1)
def check(p, st):
    if st.st_uid != 0:
        fail(p, "is not root's")
    if not stat.S_ISLNK(st.st_mode) and st.st_mode & 0o022:
        fail(p, 'may be changed by others than root')
above, p = [], top
while p != '/':
    p = os.path.dirname(p)
    above.append(p)
for a in reversed(above):
    st = os.lstat(a)
    if not stat.S_ISDIR(st.st_mode):
        fail(a, 'is not a folder')
    check(a, st)
st = os.lstat(top)
if not stat.S_ISDIR(st.st_mode):
    fail(top, 'is not a folder')
check(top, st)
def unreadable(err):
    fail(err.filename, 'could not be read')
for d, dirs, files in os.walk(top, onerror=unreadable):
    for n in dirs + files:
        q = os.path.join(d, n)
        check(q, os.lstat(q))
PYEOF
)

tool() { for t in "$HERE/$1" "$HERE/share/$1" "$PREFIX/netpy/$1"; do [ -f "$t" ] && { echo "$t"; return 0; }; done; return 0; }
# what a name is, by lstat, never through a link: folder, file, link, other, or none
KINDPY='import os, stat, sys
try:
    m = os.lstat(sys.argv[1]).st_mode
except OSError:
    sys.exit(0)
print("link" if stat.S_ISLNK(m) else "folder" if stat.S_ISDIR(m) else "file" if stat.S_ISREG(m) else "other")'
kind() { "$PY" -I -c "$KINDPY" "$1"; }
notnetpy() { say "$PREFIX does not look like a NetPy install; nothing removed"; exit 2; }
if [ -n "$ROOTMODE" ]; then
  case "$PREFIX/" in "${UHOME%/}/"*|"$HOMER/"*) say "through sudo, remove only an install outside your home folder; for $PREFIX, run its uninstall.sh as yourself; nothing removed"; exit 2;; esac
  # netpy by lstat first; then the install and everything in it root's (root runs this script and the tools beside
  # it: PREFIX is the install it is in); and only then a look at BUILD.txt inside it
  [ "$(kind "$PREFIX")" = folder ] && [ "$(kind "$PREFIX/netpy")" = folder ] || notnetpy
  if ! WHY=$("$PY" -I -c "$SAFEPY" "$PREFIX"); then
    say "through sudo, remove only an install root owns, where only root may write, and ${WHY:-$PREFIX could not be checked}; nothing removed"; exit 2
  fi
  [ "$(kind "$PREFIX/netpy/BUILD.txt")" = file ] || notnetpy
else
  [ "$(kind "$PREFIX")" = folder ] && [ "$(kind "$PREFIX/netpy")" = folder ] && [ "$(kind "$PREFIX/netpy/BUILD.txt")" = file ] || notnetpy
fi
if [ -z "$ROOTMODE" ] && { [ ! -w "$PREFIX" ] || [ ! -w "$(dirname "$PREFIX")" ]; }; then
  case "$PREFIX/" in
    # root does not remove an install inside a home folder, so sudo is no way out here
    "$HOMER/"*) say "you may not remove $PREFIX: you may not write in it, or in the folder that holds it; make both writable for you first; nothing removed"; exit 2;;
  esac
  say "you may not remove $PREFIX; for an install root owns, run: sudo $(printf %q "$PREFIX/netpy/uninstall.sh")"; exit 2
fi
RUNNING=$(tool nbrunning.py)
GUARD=$(tool nbguard.py)
# whether NetPy runs from PREFIX: through sudo, root asks the kernel what each NetBeans process runs, has open and
# has mapped (by name and by file identity), and follows no path in another program's arguments (one may be a link
# in a home that root must not look into); as you, those paths are followed as well. It answers 10 for none, which
# Python never gives by itself: 0 is "running", and any other answer is "could not be checked". A copy of
# nbrunning.py that is cut short by more than its last line feed never answers 10.
# Returns 0 when none runs, else 3 or 2, having said why: for "could not be checked", with the one line nbrunning.py
# wrote.
[ -n "$RUNNING" ] || { say "nbrunning.py is missing, so whether NetPy is running from $PREFIX is unknown; nothing removed"; exit 2; }
running_check() {
  local rc=0 why
  why=$("$PY" -I "$RUNNING" "$PREFIX" 2>&1 >/dev/null) || rc=$?
  case $rc in
    10) return 0;;
    0) say "NetPy is running from $PREFIX; close it first"; return 3;;
    *) why=${why##*$'\n'}; why=${why//[[:cntrl:]]/?}; why=${why:0:300}
       say "whether NetPy is running from $PREFIX could not be checked (${why:-nbrunning.py ended with $rc and said nothing}); nothing removed"
       return 2;;
  esac
}
running_check || exit $?

# the names the package installs: the build records them in netpy/TOP-LEVEL.txt (every top-level entry of its
# app/, plus netpy.svg); each is a plain name, which is checked before any is used
[ -s "$PREFIX/netpy/TOP-LEVEL.txt" ] || { say "$PREFIX/netpy/TOP-LEVEL.txt is missing, so what to remove is unknown; nothing removed"; exit 2; }
mapfile -t NAMES < "$PREFIX/netpy/TOP-LEVEL.txt"
for n in "${NAMES[@]}"; do
  if ! [[ $n =~ ^[A-Za-z0-9._+-]+$ ]] || [ "$n" = . ] || [ "$n" = .. ]; then
    say "$PREFIX/netpy/TOP-LEVEL.txt names \"$n\", which is not a plain name inside the install; nothing removed"; exit 2
  fi
done
# never remove the user's settings with the app (an install made before NetPy refused that layout may hold them);
# the settings are read as you
[ -n "$GUARD" ] || { say "nbguard.py is missing, so whether the install holds your settings is unknown; nothing removed"; exit 2; }
if ! WHYNOT=$(asuser "$PY" -I "$GUARD" remove "$PREFIX" "$UHOME" "${NAMES[@]}"); then
  say "${WHYNOT:-your settings could not be checked; nothing removed}"; exit 2
fi
# whether --purge may remove the settings and cache: decided now, while nbguard.py (inside the install) is there
LINKS=
LINKRC=0
[ -z "$PURGE" ] || { LINKS=$(asuser "$PY" -I "$GUARD" links "$UHOME") || LINKRC=$?; }
FOREIGN=
for e in "$PREFIX"/* "$PREFIX"/.[!.]* "$PREFIX"/..?*; do
  [ -e "$e" ] || [ -L "$e" ] || continue
  n=$(basename "$e")
  case " ${NAMES[*]} " in *" $n "*) ;; *) FOREIGN="$FOREIGN $n";; esac
done
# asked again just before anything goes: a NetPy started meanwhile stops the removal as well
running_check || exit $?
for n in "${NAMES[@]}"; do
  [ -e "$PREFIX/$n" ] || [ -L "$PREFIX/$n" ] || continue
  rm -rf -- "${PREFIX:?}/$n"
done
if [ -z "$FOREIGN" ]; then
  rmdir -- "$PREFIX"; say "removed $PREFIX"
else
  say "removed NetPy from $PREFIX; left what the installer did not put there:$FOREIGN"
fi

if asuser test -L "$UHOME/.local/bin/netpy" && [ "$(asuser readlink -- "$UHOME/.local/bin/netpy")" = "$PREFIX/bin/netbeans" ]; then
  asuser rm -f -- "$UHOME/.local/bin/netpy"; say "removed ~/.local/bin/netpy"
fi
D=$DATA_HOME/applications/netpy.desktop
if asuser test -f "$D" && { { asuser grep -qx 'X-NetPy=true' "$D" && asuser grep -qxF "X-NetPy-Prefix=${PREFIX//\\/\\\\}" "$D"; } ||
                            { asuser grep -qx 'Name=NetPy' "$D" && asuser grep -qxF "Exec=$PREFIX/bin/netbeans %F" "$D"; }; }; then
  asuser rm -f -- "$D"; say "removed the launcher entry"
fi
OLDS=$(ls -d -- "$PREFIX".old-* "$PREFIX".incoming-* 2>/dev/null || true)
[ -z "$OLDS" ] || say "earlier NetPy installs moved aside by --replace (or a stopped install's copy) are still there; remove them yourself when no longer wanted: $(echo $OLDS)"
if [ -n "$PURGE" ]; then
  if [ "$LINKRC" = 3 ]; then
    say "left your settings (~/.netpy) and cache (~/.cache/netpy) as they are, because they involve links: $LINKS. Remove them yourself when no longer wanted."
  elif [ "$LINKRC" != 0 ]; then
    say "left your settings (~/.netpy) and cache (~/.cache/netpy) as they are, because they could not be checked for links${LINKS:+: $LINKS}"
  else
    if asuser test -d "$UHOME/.netpy"; then
      KEEP=$UHOME/netpy-settings-$(date '+%Y%m%d-%H%M%S').tar.gz
      asuser tar -C "$UHOME" -czf "$KEEP" .netpy
      say "kept a copy of your settings as $KEEP"
    fi
    asuser rm -rf -- "$UHOME/.netpy" "$UHOME/.cache/netpy"; say "removed ~/.netpy and ~/.cache/netpy"
  fi
else
  say "kept your settings in ~/.netpy and the cache in ~/.cache/netpy (use --purge to remove them)"
fi
