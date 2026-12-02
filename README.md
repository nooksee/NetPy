# NetPy

NetPy is Apache NetBeans 32, trimmed, with everything for Python work built in:

- **Python**: the NetPy Python plugin (our fork of albilu/netbeansPython). Its language server is made at install
  time, offline, from wheels pinned by their hashes, so a first start downloads nothing.
- **Maven and Java**: NetBeans' own Maven support, Java editing, JUnit results and the Java debugger, so a Maven
  project (such as each of the plugin forks below) opens as a project.
- **Markdown**: the NetPy Markdown plugin (our fork of moacirrf/netbeans-markdown).
- **AI coding agents**: the AI Coder plugin, from our fork STELANetBeansPlugin (of chrisjq/AICoderNetBeansPlugin).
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

No root is needed. NetPy goes to `~/.local/share/netpy`; `--prefix DIR` names another folder for NetPy itself
(the installer refuses the home folder and shared folders such as `~/.local`). The installer adds **NetPy** to
the applications grid and the command `netpy`, but never over a file that is not NetPy's.

To install a newer NetPy over an earlier one, add `--replace`. The earlier one is moved aside to
`<prefix>.old-<time>`, not deleted. Your settings in `~/.netpy` stay as they are, and the Python plugin's settings
are carried forward.

The Python language server is made from the wheels inside the package, for the system's Python 3.14. On a system
with another Python, the installer says why it could not make the server. NetPy's Python plugin then makes it on
the first start instead, which needs the network and the `python3-venv` package.

To remove NetPy, run `~/.local/share/netpy/netpy/uninstall.sh`; add `--purge` to remove `~/.netpy` and
`~/.cache/netpy` too (a copy of your settings is kept first, as `~/netpy-settings-<time>.tar.gz`). It removes only
what the installer put there, and lists any earlier install that `--replace` moved aside.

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
| [nooksee/STELANetBeansPlugin](https://github.com/nooksee/STELANetBeansPlugin) | `stela` | chrisjq/AICoderNetBeansPlugin |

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
