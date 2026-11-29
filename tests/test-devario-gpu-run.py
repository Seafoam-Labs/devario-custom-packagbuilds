#!/usr/bin/env python3
"""Exercise the launcher without a GPU; set GPU_RUN to test an extracted copy."""

from contextlib import redirect_stdout
import importlib.machinery
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch


DEFAULT_LAUNCHER = (Path(__file__).resolve().parents[1]
                    / 'devario-installer/devario-system-integration/devario-gpu-run')
LAUNCHER = Path(os.environ.get('GPU_RUN', DEFAULT_LAUNCHER)).resolve()
# Use a stable locale for comparisons with the literal input environment.
BASE_ENV = {'PATH': os.defpath, 'LC_ALL': 'C'}
ENV_COMMAND = ['/usr/bin/env', '-0']
AMD = ('0000:03:00.0', '0x1002', '0x73bf', 'amdgpu')
NVIDIA = ('0000:01:00.0', '0x10de', '0x0001', 'nvidia')
ZINK = {
    'MESA_LOADER_DRIVER_OVERRIDE': 'zink',
    '__GLX_VENDOR_LIBRARY_NAME': 'mesa',
    '__EGL_VENDOR_LIBRARY_FILENAMES': '/usr/share/glvnd/egl_vendor.d/50_mesa.json',
}
MARKER = {'DEVARIO_TEST_MARKER': 'two words'}
# Sentinels only: the child dumps its environment without using these drivers.
GPU_POLICY = {
    'DRI_PRIME': 'pci-0000_03_00_0',
    'MESA_VK_DEVICE_SELECT': '1002:73bf',
    'MESA_VK_DEVICE_SELECT_FORCE_DEFAULT_DEVICE': '1',
    'VK_DRIVER_FILES': '/example/vulkan.json',
    'VK_LOADER_DRIVERS_SELECT': '*radeon_icd*',
    'VK_ADD_DRIVER_FILES': '/example/extra.json',
    'VK_ICD_FILENAMES': '/example/old.json',
    'VK_LOADER_DRIVERS_DISABLE': '*nouveau*',
    'VK_LOADER_DRIVERS_ENABLE': '*radv*',
    '__NV_PRIME_RENDER_OFFLOAD': '1',
    '__VK_LAYER_NV_optimus': 'NVIDIA_only',
    '__NV_PRIME_RENDER_OFFLOAD_PROVIDER': 'NVIDIA-G0',
    'GALLIUM_DRIVER': 'softpipe',
    '__EGL_VENDOR_LIBRARY_DIRS': '/example/egl-vendors',
    'LIBGL_KOPPER_DRI2': 'false',
}


def launch(*args, environment=None):
    return subprocess.run(
        [str(LAUNCHER), *args], env=BASE_ENV | (environment or {}),
        capture_output=True, text=True, timeout=10,
    )


def load_launcher():
    loader = importlib.machinery.SourceFileLoader('gpu_run_under_test', str(LAUNCHER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    if spec is None:
        raise RuntimeError(f'Cannot load launcher at {LAUNCHER}')
    module = importlib.util.module_from_spec(spec)
    with patch.object(sys, 'dont_write_bytecode', True):
        loader.exec_module(module)
    return module


class LaunchTests(unittest.TestCase):
    def child_environment(self, command, inherited):
        result = subprocess.run(
            command, env=inherited, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = (item.partition('=') for item in result.stdout.split('\0') if item)
        return {key: value for key, _, value in entries}

    def selected_environment(self, target, inherited):
        module = load_launcher()
        with (
            patch.object(module, 'devices', return_value=[AMD, NVIDIA]) as scan,
            patch.object(module, 'has_device_select_layer', return_value=True),
            patch.object(sys, 'argv', [str(LAUNCHER), target, '--', 'probe']),
            patch.dict(os.environ, inherited, clear=True),
            patch.object(module.os, 'execvpe') as execvpe,
        ):
            module.main()
        scan.assert_called_once_with()
        execvpe.assert_called_once()
        call = execvpe.call_args
        assert call is not None
        command, args, environment = call.args
        self.assertEqual((command, args), ('probe', ['probe']))
        return environment

    def test_zink_changes_only_opengl_backend_variables(self):
        mixed = MARKER | GPU_POLICY | dict.fromkeys(ZINK, 'inherited-value')
        # Check a clean graphics environment as well: zink must not add KOPPER.
        for name, inherited in (('clean', MARKER), ('mixed', mixed)):
            with self.subTest(environment=name):
                supplied = BASE_ENV | inherited
                child = self.child_environment([str(LAUNCHER), 'zink', '--', *ENV_COMMAND], supplied)
                self.assertEqual(child, supplied | ZINK)

    def test_zink_adds_no_locale_changes_beyond_python_startup(self):
        # CPython can coerce an unset or legacy locale before the launcher
        # runs. Use the shebang interpreter as a control and a non-Python
        # child so it cannot independently normalize the locale under test.
        control = ['/usr/bin/python3', '-I', '-c',
                   'import os; os.execv("/usr/bin/env", ["env", "-0"])']
        for locale in ({}, {'LC_CTYPE': 'C'}):
            with self.subTest(locale=locale):
                supplied = {'PATH': os.defpath} | MARKER | locale
                expected = self.child_environment(control, supplied)
                child = self.child_environment([str(LAUNCHER), 'zink', '--', *ENV_COMMAND], supplied)
                self.assertEqual(child, expected | ZINK)

    def test_zink_does_not_scan_pci(self):
        module = load_launcher()
        with (
            patch.object(module, 'devices', side_effect=AssertionError('zink scanned PCI')),
            patch.object(sys, 'argv', [str(LAUNCHER), 'zink', '--', 'probe']),
            patch.object(module.os, 'execvpe') as execvpe,
        ):
            module.main()
        execvpe.assert_called_once()

    def test_arguments_are_forwarded_verbatim(self):
        args = ['--title', 'two words', '', '; literal', '--']
        result = launch(
            'zink', '--', sys.executable, '-I', '-c',
            'import json, sys; print(json.dumps(sys.argv[1:]))', *args,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), args)

    def test_exit_status_is_forwarded_without_separator(self):
        result = launch('zink', sys.executable, '-I', '-c', 'raise SystemExit(23)')
        self.assertEqual(result.returncode, 23, result.stderr)

    def test_zink_requires_a_command(self):
        result = launch('zink', '--')
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_no_dcc_composes_with_zink(self):
        result = launch(
            '--no-dcc', 'zink', '--', sys.executable, '-I', '-c',
            'import os; print(os.environ["AMD_DEBUG"], os.environ["RADV_DEBUG"])',
            environment={'AMD_DEBUG': 'nodcc', 'RADV_DEBUG': 'info'},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'nodcc info,nodcc')

    def test_list_reports_bound_devices_without_launching(self):
        module = load_launcher()
        with (
            patch.object(module, 'devices', return_value=[AMD, NVIDIA]) as scan,
            patch.object(sys, 'argv', [str(LAUNCHER), '--list']),
            patch.object(module.os, 'execvpe') as execvpe,
            redirect_stdout(StringIO()) as stdout,
        ):
            self.assertEqual(module.main(), 0)
        scan.assert_called_once_with()
        execvpe.assert_not_called()
        self.assertEqual(stdout.getvalue().splitlines(), [
            '0000:03:00.0  id=1002:73bf  driver=amdgpu',
            '0000:01:00.0  id=10de:0001  driver=nvidia',
        ])

    def test_auto_keeps_existing_selection_semantics(self):
        child = self.selected_environment('auto', GPU_POLICY)
        self.assertNotIn('DRI_PRIME', child)
        self.assertNotIn('__NV_PRIME_RENDER_OFFLOAD', child)
        self.assertEqual(child['VK_DRIVER_FILES'], GPU_POLICY['VK_DRIVER_FILES'])
        self.assertNotIn('MESA_LOADER_DRIVER_OVERRIDE', child)

    def test_explicit_gpu_selection_keeps_existing_semantics(self):
        inherited = GPU_POLICY | dict.fromkeys(ZINK, 'stale') | {
            'DRI_PRIME': 'pci-0000_7f_00_0',
            'MESA_VK_DEVICE_SELECT': 'ffff:1234',
            'MESA_VK_DEVICE_SELECT_FORCE_DEFAULT_DEVICE': '0',
            'VK_LOADER_DRIVERS_SELECT': '*stale_icd*',
            '__NV_PRIME_RENDER_OFFLOAD': '0',
            '__VK_LAYER_NV_optimus': 'non_NVIDIA_only',
        }
        mesa_env = self.selected_environment(AMD[0], inherited)
        self.assertEqual(mesa_env['DRI_PRIME'], 'pci-0000_03_00_0')
        self.assertEqual(mesa_env['MESA_VK_DEVICE_SELECT'], '1002:73bf')
        self.assertEqual(mesa_env['MESA_VK_DEVICE_SELECT_FORCE_DEFAULT_DEVICE'], '1')
        self.assertEqual(mesa_env['VK_LOADER_DRIVERS_SELECT'], '*radeon_icd*')
        self.assertNotIn('MESA_LOADER_DRIVER_OVERRIDE', mesa_env)
        nvidia_env = self.selected_environment('nvidia', inherited)
        self.assertEqual(nvidia_env['__GLX_VENDOR_LIBRARY_NAME'], 'nvidia')
        self.assertEqual(nvidia_env['__NV_PRIME_RENDER_OFFLOAD'], '1')
        self.assertEqual(nvidia_env['__VK_LAYER_NV_optimus'], 'NVIDIA_only')
        self.assertNotIn('VK_DRIVER_FILES', nvidia_env)
        self.assertNotIn('MESA_LOADER_DRIVER_OVERRIDE', nvidia_env)


if __name__ == '__main__':
    unittest.main()
