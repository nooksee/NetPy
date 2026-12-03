"""netpy-build: build NetPy from pins.json, start to end, and test it.

  netpy-build all          every step below, in order, into a fresh build folder
  netpy-build fetch        download what pins.json names (if absent) and check each one
  netpy-build toolchain    unpack the build JDK and the archive's Maven
  netpy-build plugins      build each plugin from its fork at its pinned commit, with its tests
  netpy-build plan         plan the module set (config/base-modules.txt plus what the plugins need)
  netpy-build assemble     make the package tree
  netpy-build prime        make the Python server from config/pylsp.lock; check the plugin takes it as it is
  netpy-build test         install the package into a throwaway home, twice (the second with --replace), and
                           start it there, hidden, opening a small Maven project
  netpy-build pack         pack dist/netpy-<version>-linux-x64.tar.gz and its .sha256
  netpy-build sources      lay out dist/netpy-<version>-sources/: the corresponding source of every copyleft part

  netpy-build lock         not part of all: write a new config/pylsp.lock from what PyPI serves today
  netpy-build lock-jars    not part of all: write config/bundled-jars.lock from the assembled package

Work folders live outside the checkout (see netpy_build/paths.py): $NETPY_WORK or ~/.cache/netpy-build.
"""
import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, assemble, fetch, lock, pins, plan, prime, sources, testinstall, xvfb
from .paths import check_checkout, build, cache, dist, REPO


def _paths():
    b = build()
    return b, b / 'plugins', b / 'keep-modules.txt', b / 'pkg', b / 'pkg' / ('netpy-' + pins.load()['netpy']['version'])


def _extra_inputs(c):
    p = pins.load()
    return c / p['netbeans']['file'], c / p['nbjavac']['file']


def step(name, fn, *a):
    print('\n== %s' % name, flush=True)
    return fn(*a)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='netpy-build', description=__doc__.split('\n')[0])
    ap.add_argument('command', nargs='?', default='all',
                    choices=['all', 'fetch', 'toolchain', 'plugins', 'plan', 'assemble', 'prime', 'test', 'pack',
                             'sources', 'lock', 'lock-jars'])
    args = ap.parse_args(argv)
    check_checkout()
    if pins.load()['netpy']['version'] != __version__:
        raise SystemExit('refused: pins.json says %s, the package says %s' % (pins.load()['netpy']['version'], __version__))
    c = cache()
    b, plugdir, keep, pkgroot, pkg = _paths()
    archive_zip, nbjavac = _extra_inputs(c)
    cmd = args.command

    if cmd == 'lock-jars':
        rows = assemble.jar_hashes(pkg / 'app' / 'netpy')
        if not rows:
            raise SystemExit('refused: no assembled package with bundled jars at %s' % pkg)
        head = [l for l in assemble.JARS_LOCK.read_text().splitlines() if l.startswith('#')]
        assemble.JARS_LOCK.write_text('\n'.join(head + rows) + '\n')
        print('wrote %s: %d jars' % (assemble.JARS_LOCK, len(rows)))
        return 0
    if cmd == 'lock':
        text = lock.make()
        print('wrote %s: %d packages' % (lock.LOCK, len(lock.read())))
        return 0
    if cmd == 'all':
        if b.exists():
            shutil.rmtree(b)
        b.mkdir(parents=True)
    if cmd in ('all', 'fetch'):
        step('fetch', fetch.fetch, c)
    if cmd in ('all', 'toolchain'):
        step('toolchain', fetch.toolchain, c)
    if cmd in ('all', 'plugins'):
        shutil.rmtree(plugdir, ignore_errors=True)
        with xvfb.display(90) as disp:
            step('plugins', fetch.build_plugins, c, plugdir, disp)
    if cmd in ('all', 'plan'):
        nbms = sorted(plugdir.glob('*.nbm')) + [nbjavac]
        for line in step('plan', plan.plan, archive_zip, REPO / 'config' / 'base-modules.txt', keep, nbms):
            print(line)
    if cmd in ('all', 'assemble'):
        nbms = sorted(plugdir.glob('*.nbm')) + [nbjavac]
        step('assemble', assemble.assemble, c, keep, pkgroot, nbms)
    if cmd in ('all', 'prime'):
        step('prime', prime.prime, pkg)
    if cmd in ('all', 'test'):
        step('test', testinstall.test_install, pkg)
    if cmd in ('all', 'pack'):
        testinstall.check_pass(pkg)
        d = dist()
        d.mkdir(exist_ok=True)
        out = d / ('netpy-%s-linux-x64.tar.gz' % __version__)
        print('\n== pack', flush=True)
        pack_tar(pkgroot, pkg.name, out)
        (d / (out.name + '.sha256')).write_text('%s  %s\n' % (pins.digest(out), out.name))
        print('%s (%d bytes)\n%s' % (out, out.stat().st_size, (d / (out.name + '.sha256')).read_text().strip()))
    if cmd in ('all', 'sources'):
        step('sources', sources.collect, c, dist(), __version__)
    return 0


def pack_tar(root, name, out):
    """Pack root/name as out: owner and group 0 by number, so no name of the build account is in a public file, and
    nothing writable by group or others, so that the tree root unpacks is one the installer accepts through sudo."""
    subprocess.run(['tar', '--owner=0', '--group=0', '--numeric-owner', '--mode=go-w', '--sort=name',
                    '-C', str(root), '-czf', str(out), name], check=True)


if __name__ == '__main__':
    sys.exit(main())
