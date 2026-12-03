"""Guard the container base recipe's set, configuration and first-run setup."""
from collections import Counter
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / 'devario-core/devario-container-base'
BASE_RECIPE = ROOT / 'devario-core/devario-base'
BASE_CONFIG = BASE_RECIPE / 'shelly.conf'
ENTRYPOINT = 'devario-container-entrypoint'

# The explicit direct set that the image build pins per version in its
# inventory. Keep it unpinned here; the repositories roll continuously.
DEPENDS = [
    'devario-filesystem', 'devario-keyring', 'shelly-cli', 'bash', 'coreutils', 'grep',
    'sed', 'tar', 'gawk', 'findutils', 'diffutils', 'file', 'procps-ng', 'psmisc',
    'which', 'shadow', 'bzip2', 'gzip', 'xz', 'zstd', 'licenses',
    'ca-certificates-mozilla', 'ca-certificates-utils', 'curl', 'openssl', 'libarchive',
    'gnupg', 'git', 'sudo', 'sqlite',
]
STATE_DIRECTORIES = [
    'etc/shelly.d/gnupg', 'etc/shelly.d/hooks', 'usr/share/rlpm/hooks',
    'var/cache/shelly/pkg', 'var/lib/shelly',
]
SOCKET_UNITS = ['dirmngr', 'gpg-agent', 'gpg-agent-browser', 'gpg-agent-extra',
                'gpg-agent-ssh', 'keyboxd']


def pkgbuild_metadata():
    result = subprocess.run(['bash', '-euc', '''
source "$1"
printf 'pkgname\\t%s\\n' "$pkgname"
printf 'pkgver\\t%s\\n' "$pkgver"
printf 'pkgrel\\t%s\\n' "$pkgrel"
printf 'pkgdesc\\t%s\\n' "$pkgdesc"
printf 'url\\t%s\\n' "$url"
printf 'arch\\t%s\\n' "${arch[@]}"
printf 'license\\t%s\\n' "${license[@]}"
printf 'depends\\t%s\\n' "${depends[@]}"
printf 'backup\\t%s\\n' "${backup[@]}"
printf 'source\\t%s\\n' "${source[@]}"
printf 'sha256sums\\t%s\\n' "${sha256sums[@]}"
for field in provides conflicts replaces; do
  if declare -p "$field" >/dev/null 2>&1; then
    printf 'forbidden\\t%s\\n' "$field"
  fi
done
''', 'metadata', str(RECIPE / 'PKGBUILD')], capture_output=True, text=True)
    if result.returncode:
        raise AssertionError(result.stdout + result.stderr)
    fields = {}
    for line in result.stdout.splitlines():
        key, separator, value = line.partition('\t')
        if separator:
            fields.setdefault(key, []).append(value)
    return fields


def parse_config(path):
    """Return sections as ordered (key, value) lists; comments and blanks are ignored."""
    sections = {}
    current = None
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('[') and line.endswith(']'):
            current = line[1:-1]
            sections[current] = []
            continue
        if current is None:
            raise AssertionError(f'entry outside a section in {path}: {line}')
        key, separator, value = line.partition('=')
        sections[current].append((key.strip(), value.strip() if separator else None))
    return sections


def parse_srcinfo(path):
    fields = {}
    for line in path.read_text().splitlines():
        key, separator, value = line.strip().partition(' = ')
        if separator and key != 'pkgbase':
            fields.setdefault(key, []).append(value)
    return fields


def stage_package(test, recipe):
    """Run a recipe's package() with srcdir pointed at the recipe directory."""
    temporary = tempfile.TemporaryDirectory(prefix='devario-container-base-test-')
    test.addCleanup(temporary.cleanup)
    pkgdir = Path(temporary.name) / 'pkg'
    result = subprocess.run(['bash', '-euc', '''
source "$1/PKGBUILD"
srcdir=$1
pkgdir=$2
package
''', 'stage', str(recipe), str(pkgdir)], capture_output=True, text=True)
    test.assertEqual(result.returncode, 0, result.stdout + result.stderr)
    return pkgdir


def stage_entrypoint(test, marker_name='state/shelly-keyring.ready'):
    """Copy the entrypoint with its marker relocated into a scratch directory."""
    temporary = tempfile.TemporaryDirectory(prefix='devario-entrypoint-test-')
    test.addCleanup(temporary.cleanup)
    work = Path(temporary.name)
    marker = work / marker_name
    script = work / 'entrypoint'
    script.write_text((RECIPE / ENTRYPOINT).read_text().replace(
        '/var/lib/devario/shelly-keyring.ready', str(marker)))
    script.chmod(0o755)
    binary = work / 'bin'
    binary.mkdir()
    return work, script, marker, binary


class ContainerBaseRecipeTests(unittest.TestCase):
    def test_metadata_is_a_single_data_only_meta_package(self):
        fields = pkgbuild_metadata()
        self.assertEqual(fields['pkgname'], ['devario-container-base'])
        self.assertRegex(fields['pkgver'][0], r'^\d+$')
        self.assertRegex(fields['pkgrel'][0], r'^\d+$')
        self.assertEqual(fields['depends'], DEPENDS)
        self.assertEqual(fields['backup'], ['etc/shelly.conf'])
        self.assertEqual(fields['source'], ['shelly.conf', ENTRYPOINT])
        self.assertNotIn('forbidden', fields)
        self.assertEqual(len(fields['sha256sums']), len(fields['source']))

    def test_source_checksums_match_the_packaged_files(self):
        fields = pkgbuild_metadata()
        for name, expected in zip(fields['source'], fields['sha256sums']):
            actual = hashlib.sha256((RECIPE / name).read_bytes()).hexdigest()
            self.assertEqual(actual, expected, name)

    def test_srcinfo_matches_the_recipe(self):
        metadata = pkgbuild_metadata()
        source = parse_srcinfo(RECIPE / '.SRCINFO')
        self.assertEqual(source['pkgname'], ['devario-container-base'])
        for field in ('pkgdesc', 'pkgver', 'pkgrel', 'url', 'arch', 'license', 'depends',
                      'backup', 'source', 'sha256sums'):
            self.assertEqual(source.get(field), metadata.get(field), field)
        for field in ('provides', 'conflicts', 'replaces'):
            self.assertNotIn(field, source)

    def test_container_config_is_the_base_config_with_only_its_overrides(self):
        base = parse_config(BASE_CONFIG)
        container = parse_config(RECIPE / 'shelly.conf')
        self.assertEqual(set(container), set(base))
        for name in base:
            if name != 'options':
                self.assertEqual(container[name], base[name], name)
        base_options = Counter(base['options'])
        container_options = Counter(container['options'])
        self.assertEqual(base_options - container_options,
                         Counter({('DownloadUser', 'shelly-downloader'): 1}))
        self.assertEqual(container_options - base_options,
                         Counter({('DisableSandboxNetwork', None): 1}))
        options = container['options']
        self.assertIn(('HookDirMode', 'Replace'), options)
        self.assertEqual([value for key, value in options if key == 'HookDir'],
                         ['/usr/share/rlpm/hooks/', '/etc/shelly.d/hooks/'])
        self.assertIn(('GPGDir', '/etc/shelly.d/gnupg/'), options)
        self.assertIn(('ParallelDownloads', '5'), options)
        self.assertNotIn('RootDir', [key for key, _ in options])
        self.assertNotIn('DownloadUser', [key for key, _ in options])

    def test_package_installs_state_and_first_run_entrypoint(self):
        pkgdir = stage_package(self, RECIPE)
        config = pkgdir / 'etc/shelly.conf'
        entrypoint = pkgdir / 'usr/bin' / ENTRYPOINT
        self.assertEqual(config.stat().st_mode & 0o777, 0o644)
        self.assertEqual(entrypoint.stat().st_mode & 0o777, 0o755)
        self.assertEqual(entrypoint.read_text(), (RECIPE / ENTRYPOINT).read_text())
        for directory in STATE_DIRECTORIES:
            path = pkgdir / directory
            self.assertTrue(path.is_dir(), directory)
            self.assertEqual(list(path.iterdir()), [], directory)
        sysusers = pkgdir / 'usr/lib/sysusers.d/alpm.conf'
        self.assertEqual(sysusers.read_text(), 'u alpm - "Shelly Package Management" -\n')
        wants = pkgdir / 'usr/lib/systemd/system/sockets.target.wants'
        self.assertEqual(sorted(os.listdir(wants)),
                         sorted(f'{unit}@etc-shelly.d-gnupg.socket' for unit in SOCKET_UNITS))
        for unit in SOCKET_UNITS:
            self.assertEqual(os.readlink(wants / f'{unit}@etc-shelly.d-gnupg.socket'),
                             f'../{unit}@.socket')

    def test_shared_state_matches_devario_base(self):
        # package() duplicates devario-base's state directories, sysusers entry
        # and socket activation links; keep the copies from drifting apart.
        container = stage_package(self, RECIPE)
        base = stage_package(self, BASE_RECIPE)
        for directory in STATE_DIRECTORIES:
            self.assertTrue((base / directory).is_dir(), directory)
            self.assertTrue((container / directory).is_dir(), directory)
        sysusers = 'usr/lib/sysusers.d/alpm.conf'
        self.assertEqual((container / sysusers).read_bytes(), (base / sysusers).read_bytes())
        wants = 'usr/lib/systemd/system/sockets.target.wants'
        self.assertEqual(sorted(os.listdir(container / wants)), sorted(os.listdir(base / wants)))
        for name in os.listdir(base / wants):
            self.assertEqual(os.readlink(container / wants / name),
                             os.readlink(base / wants / name), name)

    def test_entrypoint_initializes_the_keyring_once(self):
        work, script, marker, binary = stage_entrypoint(self)
        calls = work / 'calls'
        bash = shutil.which('bash')
        shelly = binary / 'shelly'
        shelly.write_text(f'#!{bash}\nprintf "%s\\n" "$*" >>"$SHELLY_CALLS"\n')
        shelly.chmod(0o755)
        env = dict(os.environ, PATH=f'{binary}:{os.environ["PATH"]}', SHELLY_CALLS=str(calls))
        for expected in ('first', 'second'):
            result = subprocess.run([bash, str(script), 'bash', '-c', f'printf {expected}'],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, expected)
        self.assertTrue(marker.is_file())
        self.assertEqual(calls.read_text().splitlines(),
                         ['keyring init -n', 'keyring populate -n devario-core'])

    def test_entrypoint_reports_a_failed_keyring_setup_and_still_execs(self):
        work, script, marker, binary = stage_entrypoint(self)
        bash = shutil.which('bash')
        shelly = binary / 'shelly'
        shelly.write_text(f'#!{bash}\nexit 1\n')
        shelly.chmod(0o755)
        env = dict(os.environ, PATH=f'{binary}:{os.environ["PATH"]}')
        result = subprocess.run([bash, str(script), 'bash', '-c', 'printf still-ran'],
                                env=env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, 'still-ran')
        self.assertFalse(marker.exists())
        for line in ('shelly keyring init -n', 'shelly keyring populate -n devario-core',
                     f'install -Dm644 /dev/null {marker}'):
            self.assertIn(line, result.stderr)
        self.assertIn('writable root filesystem', result.stderr)
        self.assertIn('exec "$@"', (RECIPE / ENTRYPOINT).read_text())

    def test_entrypoint_without_a_command_falls_back_to_bash(self):
        work, script, marker, binary = stage_entrypoint(self)
        bash = shutil.which('bash')
        shelly = binary / 'shelly'
        shelly.write_text(f'#!{bash}\nexit 0\n')
        shelly.chmod(0o755)
        env = dict(os.environ, PATH=f'{binary}:{os.environ["PATH"]}')
        result = subprocess.run([bash, str(script)], env=env, input='',
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(marker.is_file())


if __name__ == '__main__':
    unittest.main()