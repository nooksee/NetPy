# NetPy

NetPy is Apache NetBeans 32, trimmed, with everything for Python work built in:

- **Python**: the NetPy Python plugin (our fork of albilu/netbeansPython). Its language server is made at install
  time, offline, from wheels pinned by their hashes, so a first start downloads nothing.
- **Maven and Java**: NetBeans' own Maven support, Java editing, JUnit results and the Java debugger, so a Maven
  project (such as each of the plugin forks below) opens as a project.
- **Markdown**: the NetPy Markdown plugin (our fork of moacirrf/netbeans-markdown).
- **AI coding agents**: the AI Coder plugin, from our fork NetPy-AICoder (of chrisjq/AICoderNetBeansPlugin).
  It gives each Claude process its own hook settings instead of writing them into the shared
  `~/.claude/settings.json`.
- **nb-javac**: Apache's build for NetBeans 32, so the Java parts NetBeans needs work without a download.
- **Its own Java**: Eclipse Temurin 21, inside the install. Nothing else needs installing.

NetPy keeps its settings in `~/.netpy` and its cache in `~/.cache/netpy`, and writes nothing under `~/.netbeans`,
so it never mixes with a stock NetBeans. AI Coder keeps each session's memory and logs in `~/.ai-coder`, as it
does in any IDE.

## Install (Ubuntu 26.04 and later, x86_64)

No release is published yet; until one is, build the package yourself (see "Build it yourself") and run the
`install.sh` inside `build/pkg/netpy-<version>/` of the work folder, or the one in the packed `dist/` file.

Download `netpy-<version>-linux-x64.tar.gz` and its `.sha256` from the Releases page, then:

```bash
sha256sum -c netpy-*-linux-x64.tar.gz.sha256
tar xzf netpy-*-linux-x64.tar.gz
cd netpy-*/
./install.sh
```

No root is needed. NetPy goes to `~/.local/share/netpy`; `--prefix DIR` names another folder for NetPy itself.
The installer refuses the home folder, shared folders such as `~/.local`, and any folder that is, holds or lies
inside NetPy's settings or cache folder, links followed. Before it changes anything, it also refuses a settings or
cache folder that is a link leading nowhere (a disk that is not mounted, say), or that lies under one (such as
`~/.cache`), and a cache folder that overlaps the settings, since it empties the cache. It adds **NetPy** to the applications grid and the
command `netpy`, but never over a file that is not NetPy's.

To install NetPy for root to own, in a folder such as `/opt/netpy`, unpack the release as root and run its
installer through sudo:

```bash
sha256sum -c netpy-*-linux-x64.tar.gz.sha256
sudo tar -xzf netpy-<version>-linux-x64.tar.gz -C /usr/local/src
sudo /usr/local/src/netpy-<version>/install.sh --prefix /opt/netpy
```

The app is then root's, and no one else can change it, an AI agent running as you included. Root runs what is in
the package, so through sudo the installer refuses a package that is not root's, or that lies where anyone but root
may change it (such as one you unpacked yourself), and a folder that anyone but root may write, that has a default
access list (ACL) giving what root makes in it to others, or that you may not reach (NetPy runs as you). It takes
the target folder as you name it, and follows no link on the way to it but root's own, so a link someone else left
cannot decide where root installs; a target in your home folder is refused as named. It works from `/`, so nothing
in the folder you start it from is read, and it takes that folder, and its own, from the system rather than from
the path your shell kept, so a link changed after you went through it cannot pick another package, or another
install to remove. Your settings, your cache, the launcher entry and the command `netpy` are still made as you, and
every look into your home folder is done as you, never as root. Before it installs, and again just before it moves
aside or removes an install, it checks that no NetPy runs from it, whosever it is. It sees a NetPy that runs from
the install by its arguments, by the files the system names under the install (what each NetBeans process runs, has
open and has mapped), and by device and inode where the same file system is seen under another name (a NetPy in a
container or behind a bind mount); it never follows the names in another program's command line, and it learns the
install's own files without following a link or opening a file, through sudo only in an install that is root's
alone. It may not see a NetPy that reaches the install through an overlay across file systems, a btrfs subvolume, or
a mount that was detached while NetPy held a file open through it, nor one that holds only a folder of the install
under another name; where the system hides processes from one another (/proc mounted with hidepid) it may not see a
NetPy of another account, nor, when root has less than full power, as in some containers, a NetPy that root has no
power over; and it takes a file really named `... (deleted)` for a removed one: close NetPy before you replace or
remove it. If it cannot tell (through sudo, one such case is a NetBeans that ends after root has read its command
line and is not yet cleared from the system's process list, where that command line does not name the install), it
leaves the install as it is, and says why. A copy of the check (`netpy/nbrunning.py`) that is missing, or cut short
by more than its last line feed, never lets it go on: it is taken as "could not be checked", or, cut so short that
nothing of the check runs, as "NetPy is running", which is a refusal too, never "none". Install a newer NetPy the
same way with `--replace`, and remove it with `sudo /opt/netpy/netpy/uninstall.sh`, which removes only the install it
is in, one root owns, outside your home folder. Keep both the unpacked release and the install on the system's own
disks, as `/usr/local/src` and `/opt` are: a disk you mounted yourself (a USB disk, or a disk image file of yours)
can be changed outside root's reach, whoever its files say they belong to. Without sudo, the installer refuses a
folder you may not write; outside your home folder it names the sudo commands to use instead.

To install a newer NetPy over an earlier one, add `--replace`. The earlier one is moved aside to
`<prefix>.old-<time>`, not deleted. Your settings in `~/.netpy` stay as they are, and the Python plugin's settings
are carried forward.

The Python language server is made from the wheels inside the package, for the system's Python 3.14. On a system
with another Python, the installer says why it could not make the server. NetPy's Python plugin then makes it on
the first start instead, which needs the network and the `python3-venv` package.

To remove NetPy, run `~/.local/share/netpy/netpy/uninstall.sh`; add `--purge` to remove `~/.netpy` and
`~/.cache/netpy` too (a copy of your settings is kept first, as `~/netpy-settings-<time>.tar.gz`). Where either of
them is a link, or the settings hold a link, `--purge` leaves both as they are and says so. It removes only what
the installer put there (each name it removes is checked first), never an install that holds your settings, and
lists any earlier install that `--replace` moved aside.

If an earlier AI Coder (1.6.8) left its hook in `~/.claude/settings.json`, the installer stops and says so, before
it changes anything. Remove that hook yourself, or run the installer with `--remove-old-aicoder-hook`, which keeps a
dated copy of the file and removes exactly that hook.

## A first start

The first start takes a little longer while NetBeans builds its list of modules. The toolbars, editor settings
and window layout come from `defaults/`.

- To open a folder of Python code as a project: **File → New Project → Python → Python Project with Existing
  Sources**. NetPy writes a `pyproject.toml` only where a folder has none of `pyproject.toml`, `setup.py` and
  `setup.cfg`, and it opens only the folder chosen.
- To open a Maven project: **File → Open Project**, and choose the folder that holds its `pom.xml`.

## The plugin forks as projects

Each plugin is a Maven project in its own fork:

| Fork | Branch | Upstream |
| --- | --- | --- |
| [nooksee/NetPy-Python](https://github.com/nooksee/NetPy-Python) | `netpy` | albilu/netbeansPython |
| [nooksee/NetPy-Markdown](https://github.com/nooksee/NetPy-Markdown) | `netpy` | moacirrf/netbeans-markdown |
| [nooksee/NetPy-AICoder](https://github.com/nooksee/NetPy-AICoder) | `netpy` | chrisjq/AICoderNetBeansPlugin |

Clone a fork on its branch and open its folder in NetPy (**File → Open Project**). NetPy builds and tests it with
Maven. A NetPy build always uses the exact commit in `pins.json`, not the branch head.

## Build it yourself

This repository is a Python project: the package `netpy_build` (in `src/`) with the command `netpy-build`, and its
tests in `tests/`.

```bash
./build.sh                 # the same as: netpy-build all
```

To work on the build itself:

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[test]'
.venv/bin/pytest
.venv/bin/netpy-build --help
```

`netpy-build` works from a checkout (an editable install, as above, or `./build.sh`); it reads `pins.json`,
`config/`, `installer/` and `defaults/` from the checkout. Run elsewhere, set `NETPY_REPO` to the checkout.

The build needs bash, git, Python 3.14 with `venv`, unzip, tar, Xvfb (`sudo apt install xvfb`, or
`NETPY_XVFB=/path/to/Xvfb`), the network, and gpg if nb-javac's Apache signature is to be checked as well.
Nothing is installed on the build machine. Its work folders are outside the checkout, in `~/.cache/netpy-build`
(or `$NETPY_WORK`), so an IDE never scans them. The release lands in `dist/`.

The steps of `netpy-build all`:

1. **fetch**: download every pinned input and check it (NetBeans 32 by SHA-512; Temurin 21 by SHA-256; nb-javac
   by SHA-1, SHA-256 and Apache's signature);
2. **toolchain**: unpack that JDK, and the Maven inside the NetBeans archive, into folders named after their pins;
3. **plugins**: build each plugin from its fork at the exact commit in `pins.json`, in a clean checkout, with its
   own tests;
4. **plan**: plan the module set. That is `config/base-modules.txt` (the chosen NetBeans modules;
   `config/base-changes.txt` says how the list came to be) plus everything the plugins need;
5. **assemble**: make the package. It removes every other module the way NetBeans' own Uninstall does, and sets
   NetPy's name, its own user folder and Java. It puts the plugins in a cluster of their own, `netpy`, with their
   licence texts and a list of the libraries they bundle;
6. **prime**: make the Python language server from `config/pylsp.lock`, every wheel checked by its hash. Then
   start the package once, hidden, to check that the Python plugin takes the server as it is;
7. **test**: install the package into a throwaway home twice, the second time with `--replace`. Then start it
   there, hidden, opening a small Maven project, and check that it calls itself NetPy, that every module loads,
   that nothing is installed on that start, that the project opens, and that nothing is written under
   `~/.netbeans`. Last, uninstall it;
8. **pack**: pack `dist/netpy-<version>-linux-x64.tar.gz`, with no user or group names in it, and its `.sha256`;
   it refuses a tree that has not passed step 7 as it is;
9. **sources**: lay out `dist/netpy-<version>-sources/`, the corresponding source of every copyleft part the package
   ships (pinned in `pins.json` by URL and SHA-256), which each binary release is published with.

## Updating a part

Every input is pinned:

- **The NetBeans archive, the JDK, nb-javac and each plugin's fork and commit**: in `pins.json`.
- **The Python language server's 137 packages**: in `config/pylsp.lock`, one wheel each, by its SHA-256.
- **The libraries the plugins bundle**: in `config/bundled-jars.lock`, each jar by its SHA-256; a build whose jars
  differ in any way stops (`netpy-build lock-jars` writes a new lock, for review).

To take a newer plugin, commit to its fork's branch, put the new commit in `pins.json`, and run `./build.sh`. To
take a newer Python server, run `netpy-build lock` (it writes a new lock from what PyPI serves that day), review
the change, and commit it. To take a newer NetBeans, you need a new archive, its new SHA-512, and a review of
`config/base-modules.txt`.

## Licences

NetPy's own files (the build package, the installer) and the defaults are under the Apache License 2.0 (`LICENSE`);
some of the defaults come from Apache NetBeans, as `NOTICE` says.
The parts it puts together keep their own licences. `NOTICE` lists each one and where its source is. A package
also carries `app/netpy/licenses/` (each plugin's licence text), `app/netpy/THIRD-PARTY.txt` (every library the
plugins bundle, with its licence), and `app/netpy/BUILD.txt` (every input, by digest and commit).
