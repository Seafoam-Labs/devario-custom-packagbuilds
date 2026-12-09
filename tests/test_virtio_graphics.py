# SPDX-License-Identifier: GPL-3.0-or-later
"""Check virtio graphics environment defaults without changing the host."""

import json
import os
import subprocess
import types
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parents[1] / "devario-installer/devario-system-integration"


@pytest.mark.parametrize(
    ("virtio", "original", "expected"),
    [
        (True, {}, {"MESA_LOADER_DRIVER_OVERRIDE": "zink", "LIBGL_KOPPER_DRI2": "true"}),
        (
            True,
            {"LIBGL_KOPPER_DRI2": "false"},
            {"MESA_LOADER_DRIVER_OVERRIDE": "zink", "LIBGL_KOPPER_DRI2": "false"},
        ),
        (True, {"MESA_LOADER_DRIVER_OVERRIDE": "virgl"}, {"MESA_LOADER_DRIVER_OVERRIDE": "virgl"}),
        (False, {}, {}),
    ],
)
def test_wrapper_defaults_and_overrides(monkeypatch, virtio, original, expected):
    graphics = types.ModuleType("graphics_session")
    # Executing the packaged helper inside a sandbox module is the point of the test.
    exec(  # noqa: S102
        compile((PACKAGE / "graphics-session").read_text(), "graphics-session", "exec"),
        graphics.__dict__,
    )
    monkeypatch.setattr(graphics.Path, "is_file", lambda *_args, **_kwargs: False)
    monkeypatch.setattr(graphics, "render_preference", lambda *_args, **_kwargs: "auto")
    monkeypatch.setattr(graphics, "virtio_only", lambda *_args, **_kwargs: virtio)
    before = dict(original)
    assert graphics.startup_environment(original) == dict(
        expected, AQUEOUS_RENDER_GPU_PREFERENCE="auto"
    )
    assert original == before


@pytest.mark.parametrize(
    ("status", "overrides", "expected"),
    [
        ("0", {}, {"MESA_LOADER_DRIVER_OVERRIDE": "zink", "LIBGL_KOPPER_DRI2": "true"}),
        (
            "0",
            {"LIBGL_KOPPER_DRI2": "false"},
            {"MESA_LOADER_DRIVER_OVERRIDE": "zink", "LIBGL_KOPPER_DRI2": "false"},
        ),
        (
            "0",
            {"MESA_LOADER_DRIVER_OVERRIDE": "virgl"},
            {"MESA_LOADER_DRIVER_OVERRIDE": "virgl", "LIBGL_KOPPER_DRI2": None},
        ),
        ("1", {}, {"MESA_LOADER_DRIVER_OVERRIDE": None, "LIBGL_KOPPER_DRI2": None}),
    ],
)
def test_uwsm_defaults_and_overrides(status, overrides, expected):
    script = (
        (PACKAGE / "61-devario-virtio.sh")
        .read_text()
        .replace("/usr/lib/devario/graphics-session", "detect_virtio")
    )
    script = (
        'detect_virtio() { return "$DETECT_STATUS"; }\n'
        + script
        + """
python3 -c 'import json,os
keys = ("MESA_LOADER_DRIVER_OVERRIDE", "LIBGL_KOPPER_DRI2")
print(json.dumps({k: os.environ.get(k) for k in keys}))'
"""
    )
    env = dict(overrides, PATH=os.environ["PATH"], DETECT_STATUS=status)
    result = subprocess.run(
        ["sh", "-c", script], env=env, capture_output=True, text=True, timeout=10, check=True
    )
    assert json.loads(result.stdout) == expected
