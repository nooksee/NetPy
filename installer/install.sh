#!/usr/bin/env bash
# NetPy installer, for Ubuntu 26.04 and later on x86_64. It needs no root and writes nothing outside the
# current user's home folder.
#
#   ./install.sh [--prefix DIR] [--replace] [--remove-old-aicoder-hook]
#
#   --prefix DIR   the NetPy folder itself (default: ~/.local/share/netpy). It must not exist yet, unless it
#                  holds an earlier NetPy and --replace is given.
#   --replace      move an earlier NetPy at DIR aside (to DIR.old-<time>) instead of refusing; nothing is
#                  deleted
#   --remove-old-aicoder-hook
#                  remove the hook AI Coder 1.6.8 left in ~/.claude/settings.json (step 0), keeping a dated copy of
#                  the file first; without it the installer refuses while that hook is there
#
# What it does:
#   0. refuses, before changing anything, while ~/.claude/settings.json holds the hook AI Coder 1.6.8 wrote (an
#      http hook to this machine that answers only while that plugin runs); NetPy's AI Coder never writes it;
#   1. copies the app (NetBeans 32 trimmed, the plugins, its own Java) to the prefix;
#   2. makes the Python plugin's language server there, offline, from the wheels in this package, each checked
#      by its sha256 (pythonlsp/pylsp.lock), with the system's Python 3.14. If that cannot be done it says why,
#      and the plugin makes the server on the first start instead, which needs the network;
#   3. if ~/.netpy/32 does not exist yet, starts it from the settings in defaults/. With --replace, it carries
#      the Python plugin's settings forward from the earlier NetPy when ~/.netpy has none of its own;
#   4. empties NetPy's cache (~/.cache/netpy/32), which NetPy rebuilds, so no list of old modules is used;
#   5. adds the launcher entry "NetPy" and the command ~/.local/bin/netpy, unless something that is not
#      NetPy's is there already;
# To remove NetPy: netpy/uninstall.sh inside the install, or uninstall.sh beside this file.
set -euo pipefail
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

HERE=$(cd "$(dirname "$0")" && pwd)
if [ ! -f "$HERE/VERSION" ] || [ ! -d "$HERE/app" ]; then
  say "run install.sh from the extracted release package (netpy-<version>/), not from the source repository"; exit 2
fi
VERSION=$(cat "$HERE/VERSION")
[ "$(uname -s)" = Linux ] && [ "$(uname -m)" = x86_64 ] || { say "this package is for Linux on x86_64"; exit 2; }
# the system's Python first: a pyenv, conda or uv python3 earlier on PATH is not the one the package is for
if [ -x /usr/bin/python3 ]; then PY=/usr/bin/python3; elif command -v python3 >/dev/null; then PY=$(command -v python3); else
  say "the installer needs python3, which Ubuntu has; install it first (sudo apt install python3)"; exit 2; fi

DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
[ -n "$PREFIX" ] || PREFIX=$DATA_HOME/netpy
case $PREFIX in "~") PREFIX=$HOME;; "~/"*) PREFIX=$HOME/${PREFIX#"~/"};; esac
# characters that NetBeans' launcher (eval, a ':'-joined class path) or a launcher entry cannot carry
case $PREFIX in *$'\n'*|*$'\t'*|*:*|*'"'*|*'$'*|*'`'*|*'\'*|*%*)
  say "refused: the folder name holds a character NetPy cannot start from (a line break, a tab, or one of : \" \$ \` \\ %)"; exit 2;; esac
PREFIX=$(realpath -m -- "$PREFIX")
HOMER=$(realpath -m -- "$HOME")
DATAR=$(realpath -m -- "$DATA_HOME")

# --prefix names the NetPy folder itself; never a shared folder, never the home folder or one above it
case "$HOMER/" in "${PREFIX%/}/"*) say "refused: $PREFIX is your home folder or holds it; --prefix names the NetPy folder itself, such as ~/.local/share/netpy"; exit 2;; esac
for shared in "$HOMER/.local" "$HOMER/.local/share" "$HOMER/.local/bin" "$DATAR" "$HOMER/.config" "$HOMER/.cache" \
              "$HOMER/.netpy" "$HOMER/Desktop" "$HOMER/Documents" "$HOMER/Downloads" "$HOMER/Applications" "$HOMER/Apps" \
              /opt /usr /usr/local /srv /var /tmp; do
  [ "$PREFIX" = "$shared" ] && { say "refused: $PREFIX is a shared folder; --prefix names the NetPy folder itself, such as $shared/netpy"; exit 2; }
done
case "$PREFIX/" in "$HERE/"*) say "refused: $PREFIX is inside this package"; exit 2;; esac
case "$PREFIX/" in "$HOMER/.netpy/"*) say "refused: $PREFIX is inside NetPy's settings folder"; exit 2;; esac

if "$PY" -I "$HERE/share/nbrunning.py" "$PREFIX" >/dev/null 2>&1; then
  say "NetPy is running from $PREFIX; close it first"; exit 3
fi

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
CS=$HOME/.claude/settings.json
if [ -f "$CS" ]; then
  N=$("$PY" -I -c "$HOOKPY" count "$CS" 2>/dev/null || true)
  if [ -n "$N" ] && [ -z "$REMOVE_HOOK" ]; then
    say "refused: ~/.claude/settings.json holds $N PreToolUse hook(s) of the shape AI Coder 1.6.8 wrote (an http hook to this machine). Nothing was changed."
    say "  Remove it yourself from \"hooks\" in that file, or run again with --remove-old-aicoder-hook (a dated copy of the file is kept first)."
    exit 2
  elif [ -n "$N" ]; then
    COPY=$("$PY" -I -c "$HOOKPY" remove "$CS")
    say "removed $N old AI Coder hook(s) from ~/.claude/settings.json; the file as it was is kept as $COPY"
  fi
fi

STAMP=$(date '+%Y%m%d-%H%M%S')
OLD=
EARLIER=
if [ -e "$PREFIX" ] || [ -L "$PREFIX" ]; then
  if [ -d "$PREFIX" ] && [ ! -L "$PREFIX" ] && [ -z "$(ls -A -- "$PREFIX")" ]; then
    :
  elif [ -f "$PREFIX/netpy/BUILD.txt" ] && [ ! -L "$PREFIX" ]; then
    [ -n "$REPLACE" ] || { say "an earlier NetPy is in $PREFIX; run again with --replace to move it aside (nothing is deleted)"; exit 2; }
    EARLIER=1
  else
    say "refused: $PREFIX exists and is not a NetPy install; --prefix names the NetPy folder itself, which must not exist yet"; exit 2
  fi
fi

# 1. the app: copied beside the prefix first, so a failed or stopped copy leaves the earlier NetPy in place
INCOMING=$PREFIX.incoming-$STAMP
undo() {
  rm -rf -- "$INCOMING"
  if [ -n "$OLD" ] && [ -d "$OLD" ] && [ ! -e "$PREFIX" ]; then mv -T -- "$OLD" "$PREFIX"; say "put the earlier NetPy back in $PREFIX"; fi
}
trap 'undo; say "stopped; the earlier state is back"; exit 130' INT TERM
trap 'undo' ERR
mkdir -p -- "$(dirname "$PREFIX")"
cp -a -- "$HERE/app" "$INCOMING"
if [ -n "$EARLIER" ]; then
  OLD=$PREFIX.old-$STAMP
  mv -T -- "$PREFIX" "$OLD"; say "moved the earlier NetPy to $OLD"
elif [ -d "$PREFIX" ]; then
  rmdir -- "$PREFIX"
fi
mv -T -- "$INCOMING" "$PREFIX"
trap - INT TERM ERR
cp -p -- "$HERE/share/netpy.svg" "$PREFIX/netpy.svg"
cp -p -- "$HERE/uninstall.sh" "$PREFIX/netpy/uninstall.sh"
cp -p -- "$HERE/share/nbrunning.py" "$PREFIX/netpy/nbrunning.py"
say "installed $VERSION in $PREFIX"

# 2. the Python plugin's language server, offline, every wheel checked by its hash
L=$PREFIX/netpy/pythonlsp
LOGF=$PREFIX/netpy/install-python.log
mkdir -p -- "$L"
for f in schema.json nb_test_runner.py toml_handler.py; do cp -p -- "$HERE/pythonlsp/$f" "$L/$f"; done
WHY=
PIPWHL=("$HERE"/pythonlsp/wheels/pip-*.whl)
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info[:2] == (3, 14) else 1)'; then
  WHY="$PY is $("$PY" -V 2>&1), and the packaged server is for Python 3.14"
elif [ ${#PIPWHL[@]} -ne 1 ] || [ ! -f "${PIPWHL[0]}" ]; then
  WHY="the package does not hold exactly one pip wheel"
elif ! "$PY" -I -m venv --without-pip "$L/.venv" >"$LOGF" 2>&1; then
  WHY="$PY -m venv failed (see $LOGF)"
elif ! env PIP_CONFIG_FILE=/dev/null PYTHONNOUSERSITE=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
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
  say "NetPy's Python plugin will make it on the first start instead; that needs the network and the python3-venv package (sudo apt install python3-venv)."
fi

# 3. the user folder, only when there is none; the Python plugin's settings carried forward from an earlier NetPy
U=$HOME/.netpy/32
if [ -e "$U" ]; then
  say "kept your existing settings in $U"
else
  mkdir -p -- "$U/config"; cp -a -- "$HERE/defaults/config/." "$U/config/"
  say "started $U from NetPy's default settings"
fi
if [ -n "$OLD" ]; then
  CARRIED=
  for f in settings.json repos.json platforms.json envs.json; do
    if [ -f "$OLD/netpy/pythonlsp/$f" ] && [ ! -e "$U/.pythonlsp/$f" ]; then
      mkdir -p -- "$U/.pythonlsp"; cp -p -- "$OLD/netpy/pythonlsp/$f" "$U/.pythonlsp/$f"; CARRIED="$CARRIED $f"
    fi
  done
  [ -z "$CARRIED" ] || say "carried the Python plugin's settings forward into $U/.pythonlsp:$CARRIED"
fi

# 4. NetPy's cache, rebuilt on the next start; left alone while any NetBeans or NetPy runs
C=$HOME/.cache/netpy/32
if [ -d "$C" ]; then
  if "$PY" -I "$HERE/share/nbrunning.py" >/dev/null 2>&1; then
    say "left NetPy's cache as it is, because a NetBeans or NetPy is running"
  else
    rm -rf -- "$C"; say "emptied NetPy's cache; the next start rebuilds it"
  fi
fi

# 5. launcher entry and command, never over a file that is not NetPy's
BIN=$HOME/.local/bin
APPS=$DATA_HOME/applications
mkdir -p -- "$BIN" "$APPS"
if [ ! -e "$BIN/netpy" ] && [ ! -L "$BIN/netpy" ] || { [ -L "$BIN/netpy" ] && [[ $(readlink -- "$BIN/netpy") == */bin/netbeans ]]; }; then
  WAS=$(readlink -- "$BIN/netpy" 2>/dev/null || true)
  if [ -n "$WAS" ] && [ "$WAS" != "$PREFIX/bin/netbeans" ] && [ -x "$WAS" ]; then
    say "the command netpy started the NetPy at ${WAS%/bin/netbeans}; it now starts this one"
  fi
  ln -sfn -- "$PREFIX/bin/netbeans" "$BIN/netpy"
else
  say "left $BIN/netpy as it is: it is not NetPy's. Start NetPy with: $PREFIX/bin/netbeans"
fi
D=$APPS/netpy.desktop
# NetPy's entry: one this installer wrote (X-NetPy=true), or the one NetPy 32.1.0 wrote (Name=NetPy, its Exec line)
if [ ! -e "$D" ] || grep -qx 'X-NetPy=true' "$D" || { grep -qx 'Name=NetPy' "$D" && grep -qx 'Exec=.*/bin/netbeans %F' "$D"; }; then
  "$PY" -I - "$PREFIX" "$D" <<'EOF'
import sys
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
with open(out, 'w') as f:
    f.write('\n'.join(lines) + '\n')
EOF
else
  say "left $D as it is: it is not NetPy's"
fi

{ echo "NetPy $VERSION installed $(date -u '+%Y-%m-%dT%H:%M:%SZ') into $PREFIX"
  if [ -z "$WHY" ]; then echo "python server: made offline from pylsp.lock"; else echo "python server: left for the plugin ($WHY)"; fi
  [ -z "$OLD" ] || echo "earlier NetPy moved to $OLD"; } > "$PREFIX/netpy/INSTALL.txt"
case ":$PATH:" in
  *":$BIN:"*) say "done: start NetPy from the applications grid, or with: netpy";;
  *) say "done: start NetPy from the applications grid, or with: $PREFIX/bin/netbeans ($BIN is not on your PATH yet; it will be after you log in again)";;
esac
