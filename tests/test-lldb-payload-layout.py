#!/usr/bin/env python3
"""Guard the lldb recipe and payload shape against the published lldb-23.1.2-1 archive.

The recipe builds lldb standalone against the installed llvm/clang CMake configs,
pins every optional feature instead of autodetecting it, and reproduces the
published payload's flattened API headers and triple-compiled Python modules.
This test re-runs package() over a recorded copy of the install output, holds the
dependency metadata to what the published binaries actually link (readelf -d),
and keeps the version in lockstep with the rest of the LLVM family. The stable
payload set is asserted, not the full file list, so a version bump that adds or
removes a tool fails on the payload diff, not here. The build flags that make
the synthesized install output real are asserted too: LLVM_BUILD_DOCS for the
man pages and LLVM_BUILD_UTILS for lldb-tblgen.
"""

import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / 'devario-core' / 'lldb'

# lldb-tblgen is a build tool, but it ships: llvm's CommandGuide documents it
# and the 23.1.2 payload carried it.
BINARIES = ['lldb', 'lldb-argdumper', 'lldb-dap', 'lldb-instr', 'lldb-mcp',
            'lldb-server', 'lldb-tblgen', 'yaml2macho-core']
# The 11 non-API headers the install output puts directly under include/lldb.
TOP_HEADERS = ['lldb-defines.h', 'lldb-enumerations.h', 'lldb-forward.h',
               'lldb-private-enumerations.h', 'lldb-private-forward.h',
               'lldb-private.h', 'lldb-private-interfaces.h',
               'lldb-private-types.h', 'lldb-public.h', 'lldb-types.h',
               'lldb-versioning.h']
# A stable subset of the API headers; package() must flatten each into
# include/lldb alongside the originals in include/lldb/API.
API_HEADERS = ['LLDB.h', 'SBAddress.h', 'SBBreakpoint.h',
               'SBCommandInterpreter.h', 'SBDebugger.h', 'SBError.h',
               'SBProcess.h', 'SBTarget.h', 'SBThread.h', 'SBValue.h']
PY_MODULES = ['__init__.py', 'embedded_interpreter.py',
              'formatters/__init__.py', 'native/__init__.py',
              'plugins/__init__.py', 'utils/__init__.py']
PYDIR = 'lib/python{}.{}/site-packages/lldb'.format(*sys.version_info[:2])

# readelf -d over every ELF in the published 23.1.2 payload (binaries,
# liblldb*.so*, _lldb.abi3.so): the union of NEEDED entries mapped to the
# package that ships each soname. liblldb.so.23.1 is shipped by lldb itself.
# libcurl is direct because the Debuginfod/SymStore plugins statically link
# LLVMDebuginfod/LLVMHTTP; libzstd is direct via lldb-tblgen. Dropping curl or
# zstd from depends is what this map exists to catch.
SONAME_PACKAGES = {
    'libclang-cpp.so.23.1': 'clang',
    'libLLVM.so.23.1': 'llvm-libs',
    'libcurl.so.4': 'curl',
    'libedit.so.0': 'libedit',
    'libformw.so.6': 'ncurses',
    'libncursesw.so.6': 'ncurses',
    'libpanelw.so.6': 'ncurses',
    'liblzma.so.5': 'xz',
    'libxml2.so.16': 'libxml2',
    'libz.so.1': 'zlib',
    'libzstd.so.1': 'zstd',
    'libpython{}.{}.so.1.0'.format(*sys.version_info[:2]): 'python',
    'libstdc++.so.6': 'libstdc++',
    'libgcc_s.so.1': 'libgcc',
    'libm.so.6': 'glibc',
    'libc.so.6': 'glibc',
    'ld-linux-x86-64.so.2': 'glibc',
}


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


def fake_install(root):
    """Materialize what `DESTDIR=$pkgdir ninja install` produces for a
    standalone lldb build, before package()'s flattening and compileall passes:
    API headers only under include/lldb/API, the liblldb symlink chain, the
    Python modules with their two payload symlinks, and both man pages."""
    ver = pkgver()
    major_minor = '.'.join(ver.split('.')[:2])
    base = root / f'llvm-project-{ver}.src' / 'lldb'
    (base / 'build').mkdir(parents=True)
    (base / 'LICENSE.TXT').write_text('Apache-2.0 WITH LLVM-exception\n')
    install = base / 'build' / 'install'

    paths = [f'usr/bin/{name}' for name in BINARIES]
    paths += [f'usr/include/lldb/API/{name}' for name in API_HEADERS]
    paths += [f'usr/include/lldb/{name}' for name in TOP_HEADERS]
    paths += [f'usr/lib/liblldb.so.{ver}',
              f'usr/lib/liblldbIntelFeatures.so.{major_minor}',
              'usr/share/man/man1/lldb.1', 'usr/share/man/man1/lldb-server.1']
    paths += [f'usr/{PYDIR}/{name}' for name in PY_MODULES]
    for path in paths:
        target = install / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('')

    links = {
        f'usr/lib/liblldb.so.{major_minor}': f'liblldb.so.{ver}',
        'usr/lib/liblldb.so': f'liblldb.so.{major_minor}',
        'usr/lib/liblldbIntelFeatures.so': f'liblldbIntelFeatures.so.{major_minor}',
        f'usr/{PYDIR}/native/_lldb.abi3.so': '../../../../liblldb.so',
        f'usr/{PYDIR}/lldb-argdumper': '../../../../bin/lldb-argdumper',
    }
    for path, target in links.items():
        link = install / path
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(target)


def run_package(scratch):
    """Run the recipe's package() with `ninja` stubbed to copy the recorded
    install output into $pkgdir, which is where DESTDIR would have written it."""
    srcdir, pkgdir = scratch / 'src', scratch / 'pkg'
    fake_install(srcdir)
    result = subprocess.run(
        ['bash', '-e', '-c',
         'source "$1"; srcdir="$2"; pkgdir="$3"; '
         'ninja() { mkdir -p "$pkgdir"; '
         'cp -a "$srcdir/llvm-project-$pkgver.src/lldb/build/install/." "$pkgdir/"; }; '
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


class LldbPayloadLayout(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ver = pkgver()
        self.major_minor = '.'.join(self.ver.split('.')[:2])
        self.pkgusr = run_package(Path(self._tmp.name))
        self.files, self.links = payload(self.pkgusr)

    def tearDown(self):
        self._tmp.cleanup()

    def test_stable_payload_present(self):
        expected = {f'bin/{name}' for name in BINARIES}
        expected |= {f'include/lldb/API/{name}' for name in API_HEADERS}
        expected |= {f'include/lldb/{name}' for name in TOP_HEADERS}
        expected |= {f'lib/liblldb.so.{self.ver}',
                     f'lib/liblldbIntelFeatures.so.{self.major_minor}',
                     'share/man/man1/lldb.1', 'share/man/man1/lldb-server.1',
                     'share/licenses/lldb/LICENSE'}
        expected |= {f'{PYDIR}/{name}' for name in PY_MODULES}
        self.assertTrue(expected <= self.files,
                        f'missing: {sorted(expected - self.files)}')

    def test_api_headers_flattened(self):
        for name in API_HEADERS:
            self.assertIn(f'include/lldb/{name}', self.files)
            self.assertEqual(
                (self.pkgusr / 'include/lldb' / name).read_bytes(),
                (self.pkgusr / 'include/lldb/API' / name).read_bytes())

    def test_symlink_targets_match_published_payload(self):
        expected = {
            f'lib/liblldb.so.{self.major_minor}': f'liblldb.so.{self.ver}',
            'lib/liblldb.so': f'liblldb.so.{self.major_minor}',
            'lib/liblldbIntelFeatures.so': f'liblldbIntelFeatures.so.{self.major_minor}',
            f'{PYDIR}/native/_lldb.abi3.so': '../../../../liblldb.so',
            f'{PYDIR}/lldb-argdumper': '../../../../bin/lldb-argdumper',
        }
        for name, target in expected.items():
            self.assertEqual(self.links.get(name), target, name)

    def test_python_modules_triple_compiled(self):
        tag = sys.implementation.cache_tag
        for module in PY_MODULES:
            stem = Path(module).stem
            directory = os.path.normpath(f'{PYDIR}/{Path(module).parent}')
            for suffix in ('', '.opt-1', '.opt-2'):
                self.assertIn(
                    f'{directory}/__pycache__/{stem}.{tag}{suffix}.pyc',
                    self.files)

    def test_no_static_archives(self):
        self.assertFalse([name for name in self.files if name.endswith('.a')],
                         'the published lldb ships no static archives')

    def test_version_lockstep_with_family(self):
        # ClangConfig.cmake requires the exact LLVM version it was built
        # against, and the family publishes in lockstep.
        for sibling in ('llvm', 'clang'):
            text = (ROOT / 'devario-core' / sibling / 'PKGBUILD').read_text()
            sibling_ver = re.search(r'^pkgver=(\S+)$', text, re.M).group(1)
            self.assertEqual(self.ver, sibling_ver, sibling)

    def test_dependency_metadata(self):
        depends = recipe_array('depends')
        makedepends = recipe_array('makedepends')
        for entry in ('llvm-libs=$pkgver', 'clang=$pkgver', 'curl', 'zstd'):
            self.assertIn(entry, depends)
        for entry in ('llvm=$pkgver', 'clang=$pkgver', 'swig'):
            self.assertIn(entry, makedepends)
        bare = {entry.split('=')[0] for entry in depends}
        for soname, package in SONAME_PACKAGES.items():
            self.assertIn(package, bare,
                          f'{soname} is a direct NEEDED entry of the published '
                          f'payload but {package} is not in depends')

    def test_build_shape(self):
        text = read_pkgbuild()
        self.assertNotRegex(text, r'^check\(\)',
                            'the lit suite is not runnable standalone; no check()')
        self.assertIn('!lto', recipe_array('options'))
        # Every optional feature is pinned so a missing build dep fails
        # configure instead of silently producing a featureless lldb, and
        # autodetection cannot attach an undeclared tree-sitter runtime dep.
        for option in ('-DLLDB_INCLUDE_TESTS=OFF',
                       '-DLLDB_ENABLE_SWIG=ON',
                       '-DLLDB_ENABLE_PYTHON=ON',
                       '-DLLDB_ENABLE_PYTHON_LIMITED_API=ON',
                       '-DLLDB_ENABLE_LIBEDIT=ON',
                       '-DLLDB_ENABLE_CURSES=ON',
                       '-DLLDB_ENABLE_LZMA=ON',
                       '-DLLDB_ENABLE_LIBXML2=ON',
                       '-DLLDB_ENABLE_LUA=OFF',
                       '-DLLDB_ENABLE_TREESITTER=OFF',
                       '-DCMAKE_SKIP_INSTALL_RPATH=ON',
                       '-DLLDB_NO_INSTALL_DEFAULT_RPATH=ON',
                       # Without this the man target has no install rule.
                       '-DLLVM_BUILD_DOCS=ON',
                       '-DLLVM_ENABLE_SPHINX=ON',
                       '-DSPHINX_OUTPUT_HTML=OFF',
                       '-DSPHINX_OUTPUT_MAN=ON',
                       # docs-lldb-man inherits -W by default, but the
                       # website-only pages use directives the man build does
                       # not register; with -W the man target fails.
                       '-DSPHINX_WARNINGS_AS_ERRORS=OFF',
                       # Without this lldb-tblgen is built but not installed.
                       '-DLLVM_BUILD_UTILS=ON',
                       '-DLLVM_LINK_LLVM_DYLIB=ON',
                       '-DCLANG_LINK_CLANG_DYLIB=ON'):
            self.assertIn(option, text)
        self.assertIn('docs-lldb-man', text)


if __name__ == '__main__':
    unittest.main(verbosity=2)
