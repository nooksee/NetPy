#!/usr/bin/env bash
# Remove NetPy.
#
#   uninstall.sh [--prefix DIR] [--purge]
#
#   --prefix DIR   the NetPy folder (default: the install this script sits in, else ~/.local/share/netpy)
#   --purge        also remove your NetPy settings and cache (~/.netpy, ~/.cache/netpy); a copy of the settings
#                  is kept first, as ~/netpy-settings-<time>.tar.gz
#
# It removes only what the installer put there: the names the package installs inside DIR (then DIR itself,
# if nothing else is left), the command ~/.local/bin/netpy and the launcher entry when they point at DIR. It
# lists any earlier NetPy that an install with --replace moved aside (DIR.old-<time>), and leaves them.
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
HERE=$(cd "$(dirname "$0")" && pwd)
DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
if [ -z "$PREFIX" ]; then
  # inside an install this script is PREFIX/netpy/uninstall.sh
  if [ -f "$HERE/BUILD.txt" ] && [ "$(basename "$HERE")" = netpy ]; then PREFIX=$(dirname "$HERE"); else PREFIX=$DATA_HOME/netpy; fi
fi
case $PREFIX in "~") PREFIX=$HOME;; "~/"*) PREFIX=$HOME/${PREFIX#"~/"};; esac
PREFIX=$(realpath -m -- "$PREFIX")

RUNNING=
for r in "$HERE/nbrunning.py" "$HERE/share/nbrunning.py" "$PREFIX/netpy/nbrunning.py"; do
  [ -f "$r" ] && { RUNNING=$r; break; }
done
PY=python3; [ -x /usr/bin/python3 ] && PY=/usr/bin/python3
if [ -n "$RUNNING" ] && "$PY" -I "$RUNNING" "$PREFIX" >/dev/null 2>&1; then
  say "NetPy is running from $PREFIX; close it first"; exit 3
fi
[ -f "$PREFIX/netpy/BUILD.txt" ] && [ ! -L "$PREFIX" ] || { say "$PREFIX does not look like a NetPy install; nothing removed"; exit 2; }

# the names the package installs: the build records them in netpy/TOP-LEVEL.txt (every top-level entry of its
# app/, plus netpy.svg); none of them holds a space
[ -s "$PREFIX/netpy/TOP-LEVEL.txt" ] || { say "$PREFIX/netpy/TOP-LEVEL.txt is missing, so what to remove is unknown; nothing removed"; exit 2; }
NAMES=$(tr '\n' ' ' < "$PREFIX/netpy/TOP-LEVEL.txt")
FOREIGN=
for e in "$PREFIX"/* "$PREFIX"/.[!.]* "$PREFIX"/..?*; do
  [ -e "$e" ] || [ -L "$e" ] || continue
  n=$(basename "$e")
  case " $(echo $NAMES) " in *" $n "*) ;; *) FOREIGN="$FOREIGN $n";; esac
done
for n in $NAMES; do
  [ -e "$PREFIX/$n" ] || [ -L "$PREFIX/$n" ] || continue
  rm -rf -- "${PREFIX:?}/$n"
done
if [ -z "$FOREIGN" ]; then
  rmdir -- "$PREFIX"; say "removed $PREFIX"
else
  say "removed NetPy from $PREFIX; left what the installer did not put there:$FOREIGN"
fi

if [ -L "$HOME/.local/bin/netpy" ] && [ "$(readlink -- "$HOME/.local/bin/netpy")" = "$PREFIX/bin/netbeans" ]; then
  rm -f -- "$HOME/.local/bin/netpy"; say "removed ~/.local/bin/netpy"
fi
D=$DATA_HOME/applications/netpy.desktop
if [ -f "$D" ] && { { grep -qx 'X-NetPy=true' "$D" && grep -qxF "X-NetPy-Prefix=${PREFIX//\\/\\\\}" "$D"; } ||
                   { grep -qx 'Name=NetPy' "$D" && grep -qxF "Exec=$PREFIX/bin/netbeans %F" "$D"; }; }; then
  rm -f -- "$D"; say "removed the launcher entry"
fi
OLDS=$(ls -d -- "$PREFIX".old-* "$PREFIX".incoming-* 2>/dev/null || true)
[ -z "$OLDS" ] || say "earlier NetPy installs moved aside by --replace (or a stopped install's copy) are still there; remove them yourself when no longer wanted: $(echo $OLDS)"
if [ -n "$PURGE" ]; then
  if [ -d "$HOME/.netpy" ]; then
    KEEP=$HOME/netpy-settings-$(date '+%Y%m%d-%H%M%S').tar.gz
    tar -C "$HOME" -czf "$KEEP" .netpy
    say "kept a copy of your settings as $KEEP"
  fi
  rm -rf -- "$HOME/.netpy" "$HOME/.cache/netpy"; say "removed ~/.netpy and ~/.cache/netpy"
else
  say "kept your settings in ~/.netpy and the cache in ~/.cache/netpy (use --purge to remove them)"
fi
