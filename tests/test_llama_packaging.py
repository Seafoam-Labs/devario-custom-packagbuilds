"""Exercise GGML split-package ownership without a GPU or installed SDKs."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "devario-libs/ggml/PKGBUILD"
PACKAGES: tuple[str, ...] = (
    "ggml",
    "ggml-cuda",
    "ggml-vulkan",
    "ggml-zendnn",
    "ggml-openvino",
)


def test_split_packages_cover_install_without_overlapping_files(tmp_path):
    work = tmp_path
    # Model the CMake install tree, including the CPU dispatch fallback.
    files = [
        "usr/include/ggml.h",
        "usr/lib/libggml.so.0.26.0",
        "usr/lib/cmake/ggml/ggml-config.cmake",
        "usr/lib/pkgconfig/ggml.pc",
        "usr/lib/ggml/libggml-cpu-x64.so",
        "usr/lib/ggml/libggml-cpu-haswell.so",
        *[f"usr/lib/ggml/lib{name}.so" for name in PACKAGES[1:]],
    ]
    for name in files:
        p = work / "staging" / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(name)
    (work / "staging/usr/lib/libggml.so").symlink_to("libggml.so.0.26.0")
    (work / "ggml").mkdir()
    (work / "ggml/LICENSE").write_text("fixture license")

    owners: dict[str, str] = {}
    for name in PACKAGES:
        dest = work / "packages" / name
        dest.mkdir(parents=True)
        subprocess.run(
            [
                "bash",
                "-ec",
                (
                    'source "$1"; cd "$2"; pkgname=$3; '
                    'pkgdir=$4; "package_$pkgname"'
                ),
                "bash",
                str(RECIPE),
                str(work),
                name,
                str(dest),
            ],
            check=True,
            capture_output=True,
        )
        for p in dest.rglob("*"):
            if p.is_file() or p.is_symlink():
                relative = p.relative_to(dest).as_posix()
                assert relative not in owners, f"file conflict: {relative}"
                owners[relative] = name

    for name in files + ["usr/lib/libggml.so"]:
        assert name in owners, f"lost installed file: {name}"
    for name in PACKAGES[1:]:
        assert owners[f"usr/lib/ggml/lib{name}.so"] == name
    assert owners["usr/lib/ggml/libggml-cpu-x64.so"] == "ggml"
    for name in PACKAGES:
        assert owners[f"usr/share/licenses/{name}/LICENSE"] == name


def recipe_metadata(work: Path) -> dict[str, list[str]]:
    # No makepkg on this host: source the PKGBUILD and run each package_<name>
    # with only the file-install commands stubbed, then dump the resulting depends.
    # Each package function mkdirs $PWD/pkg-<name>, so run them in a scratch root
    # rather than leaving those trees in the caller's working directory.
    output = subprocess.run(
        [
            "bash",
            "-c",
            """
set -e
source "$1"
for name in "${pkgname[@]}"; do
  (
    pkgname="$name"
    pkgdir="$PWD/pkg-$name"
    mkdir -p "$pkgdir"
    cp() { :; }
    rm() { :; }
    install() { :; }
    "package_$name"
    printf '==>%s\\n' "$name"
    for dep in "${depends[@]}"; do printf 'depends = %s\\n' "$dep"; done
  )
done
""",
            "bash",
            str(RECIPE),
        ],
        cwd=work,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    sections: dict[str, list[str]] = {}
    for block in output.split("==>")[1:]:
        lines = block.splitlines()
        sections[lines[0]] = [
            line.split(" = ", 1)[1]
            for line in lines[1:]
            if line.startswith("depends = ")
        ]
    return sections


def test_cpu_install_does_not_require_accelerator_runtimes(tmp_path):
    sections = recipe_metadata(tmp_path)
    base = sections["ggml"]
    assert base
    assert set(base).isdisjoint(
        {"cuda", "nccl", "zendnn", "openvino", "vulkan-icd-loader"}
    )
    pin = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; printf "%s-%s" "$pkgver" "$pkgrel"',
            "bash",
            str(RECIPE),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    for name in PACKAGES[1:]:
        assert f"ggml={pin}" in sections[name]
