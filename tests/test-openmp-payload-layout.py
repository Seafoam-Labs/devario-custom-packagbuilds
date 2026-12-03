#!/usr/bin/env python3
"""Guard the openmp payload shape against the published openmp-23.1.2-1 archive.

The recipe drives a standalone `runtimes` build, whose install output is not the
layout the published package carries: such a build has LLVM_TREE_AVAILABLE=OFF,
so it installs its headers into usr/include instead of clang's resource directory,
and it puts the libraries in a per-target subdirectory. The recipe repairs both,
and this test runs that repair over a recorded copy of the install output so a
version bump (LLVM 24 moves the resource directory to lib/clang/24/include) shows
up here rather than on a ROCm machine that cannot start libomp. The dependency
metadata is held to what the published libraries actually link, which is not what
Arch's split llvm pkgbase declares for every output.
"""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / 'devario-core' / 'openmp'

CHOST = 'x86_64-pc-linux-gnu'
HEADERS = ['omp.h', 'omp-tools.h', 'ompt.h', 'ompt-multiplex.h', 'ompx.h']
LIBRARIES = ['libomp.so', 'libompd.so', 'libarcher.so']
GDB_SCRIPTS = [
    '__init__.py',
    'frame_filter.py',
    'ompd.py',
    'ompd_address_space.py',
    'ompd_callbacks.py',
    'ompd_handles.py',
]


def read_pkgbuild():
    return (RECIPE / 'PKGBUILD').read_text()


def pkgver():
    return re.search(r'^pkgver=(\S+)$', read_pkgbuild(), re.M).group(1)


def recipe_array(name):
    """Quoted elements of a top-level PKGBUILD array, [] when it is not declared."""
    match = re.search(rf'^{name}=\((.*?)\)', read_pkgbuild(),
                      re.MULTILINE | re.DOTALL)
    if match is None:
        return []
    return re.findall(r"""['"]([^'"]*)['"]""", match.group(1))


def fake_install(root, per_target=True):
    """Materialize what `DESTDIR=$pkgdir ninja -C build install` produces for an
    LLVM 23 standalone openmp runtimes build. libompd.so is included because it
    installs outside the openmp CMake component. per_target=False stands for an
    install output whose libraries are not in the per-target directory, which
    the recipe must refuse rather than package without the flat usr/lib links."""
    paths = [f'usr/include/{name}' for name in HEADERS]
    if not per_target:
        paths += [f'usr/lib/{name}' for name in LIBRARIES]
    else:
        paths += [f'usr/lib/{CHOST}/{name}' for name in LIBRARIES + ['libarcher_static.a']]
        paths.append(f'usr/lib/{CHOST}/cmake/openmp/FindOpenMPTarget.cmake')
    paths += [f'usr/share/gdb/python/ompd/{name}' for name in GDB_SCRIPTS]
    paths.append('usr/share/gdb/python/ompd/ompdModule.so')
    for path in paths:
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('')
    license_dir = root / f'llvm-project-{pkgver()}.src/openmp'
    license_dir.mkdir(parents=True, exist_ok=True)
    (license_dir / 'LICENSE.TXT').write_text('Apache-2.0 WITH LLVM-exception\n')


def run_package(scratch, per_target=True):
    """Run the recipe's package() with `ninja` stubbed to move the recorded
    install output into $pkgdir, which is where DESTDIR would have written it."""
    srcdir, pkgdir = scratch / 'src', scratch / 'pkg'
    # The source tree only has to exist for package()'s cd and its license file;
    # fake_install also leaves the install output at srcdir/usr.
    fake_install(srcdir, per_target)
    result = subprocess.run(
        ['bash', '-e', '-c',
         'source "$1"; srcdir="$2"; pkgdir="$3"; CHOST=' + CHOST + '; '
         'ninja() { mkdir -p "$pkgdir"; mv "$srcdir/usr" "$pkgdir/usr"; }; '
         'cd "$srcdir"; package',
         'fixture', str(RECIPE / 'PKGBUILD'), str(srcdir), str(pkgdir)],
        capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    return pkgdir / 'usr'


def payload(pkgusr):
    files, links = set(), {}
    for path in sorted(pkgusr.rglob('*')):
        name = path.relative_to(pkgusr).as_posix()
        if path.is_symlink():
            links[name] = os.readlink(path)
        elif path.is_file():
            files.add(name)
    return files, links


class OpenmpPayloadLayout(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.major = pkgver().split('.')[0]
        self.pkgusr = run_package(Path(self._tmp.name))
        self.files, self.links = payload(self.pkgusr)

    def tearDown(self):
        self._tmp.cleanup()

    def expected_files(self):
        tag = sys.implementation.cache_tag
        files = {f'lib/clang/{self.major}/include/{name}' for name in HEADERS}
        files |= {f'lib/{CHOST}/{name}' for name in LIBRARIES}
        files.add(f'lib/{CHOST}/cmake/openmp/FindOpenMPTarget.cmake')
        files |= {f'share/gdb/python/ompd/{name}' for name in GDB_SCRIPTS}
        files.add('share/gdb/python/ompd/ompdModule.so')
        files.add('share/licenses/openmp/LICENSE')
        for script in GDB_SCRIPTS:
            stem = script[: -len('.py')]
            for suffix in ('', '.opt-1', '.opt-2'):
                files.add(f'share/gdb/python/ompd/__pycache__/{stem}.{tag}{suffix}.pyc')
        return files

    def expected_links(self):
        links = {f'include/{name}': f'../lib/clang/{self.major}/include/{name}'
                 for name in HEADERS}
        links.update({f'lib/{name}': f'{CHOST}/{name}' for name in LIBRARIES})
        links[f'lib/cmake/openmp'] = f'../{CHOST}/cmake/openmp'
        return links

    def test_files_match_published_payload(self):
        self.assertEqual(self.files, self.expected_files())

    def test_header_and_library_links_match_published_payload(self):
        self.assertEqual(self.links, self.expected_links())

    def test_no_static_archives(self):
        self.assertFalse([name for name in self.files if name.endswith('.a')],
                         'the published openmp ships no static archives')

    def test_fails_without_per_target_directory(self):
        # The mirror pass globs usr/lib/$CHOST, so a moved install output has to
        # abort package() instead of yielding a tree with no /usr/lib/libomp.so.
        with (tempfile.TemporaryDirectory() as tmp,
              self.assertRaises(AssertionError) as caught):
            run_package(Path(tmp), per_target=False)
        self.assertIn('no per-target runtime directory', caught.exception.args[0])

    def test_runtimes_build_shape(self):
        # Removing these reintroduces the standalone-openmp failure and drops the
        # per-target directory the flat links point into.
        text = read_pkgbuild()
        for option in ('-S runtimes',
                       '-DLLVM_ENABLE_RUNTIMES=openmp',
                       '-DLLVM_DEFAULT_TARGET_TRIPLE=$CHOST',
                       '-DLLVM_ENABLE_PER_TARGET_RUNTIME_DIR=ON',
                       '-DLIBOMP_INSTALL_ALIASES=OFF'):
            self.assertIn(option, text)

    def test_dependency_metadata(self):
        # readelf -d on the published 23.1.2 libraries: libomp.so needs libc only,
        # libompd.so and libarcher.so add libstdc++/libm/libgcc_s. llvm-libs, libelf
        # and libffi come from Arch's shared pkgbase depends and are linked by
        # nothing here; every consumer reaches them through its own dependencies.
        self.assertEqual(recipe_array('depends'), ['glibc', 'libstdc++', 'libgcc'])
        # The headers install into clang's resource directory, and the runtimes
        # build never invokes the lit/FileCheck that the llvm package supplies.
        self.assertIn('clang=$pkgver', recipe_array('makedepends'))
        self.assertNotIn('llvm', recipe_array('makedepends'))
        # offload is an orphan whose device bitcode is coupled to clang's version,
        # so recommending it here advertises a combination that cannot work.
        self.assertFalse([entry for entry in recipe_array('optdepends')
                          if entry.split(':')[0] == 'offload'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
