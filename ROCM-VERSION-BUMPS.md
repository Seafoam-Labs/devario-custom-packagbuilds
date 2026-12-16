# ROCm version bumps

Reference for moving the ROCm stack in this tree to a new upstream release:
what to edit, the order to build and publish in, and how to package the result for
bulk upload. It applies to any release, not to one wave. Per-wave state (pending
lists, version tables, job ids) belongs in a temporary plan doc that is deleted when
the wave ships; this file stays.

Related: [DEPENDENCY-BUILDS.md](DEPENDENCY-BUILDS.md) (the plan mechanics, and where the
stack's open publication gaps are tracked), [KDE-VERSION-BUMPS.md](KDE-VERSION-BUMPS.md)
(the same wave pattern, and the bulk-upload intake rules this doc leans on),
[AGENTS.md](AGENTS.md) (`.SRCINFO`, checksums, isolated builds, archive hygiene).

## The stack

The stack is the `rocm*`, `hip*`, `roc*`, `hsa*`, `miopen*`, `rccl*`,
`composable*`, `migraphx*` and `python-tensile*` recipes across `devario-core`,
`devario-libs` and `devario-development` (currently 37 recipe folders: 11 in
`devario-core`, 24 in `devario-libs`, 2 in `devario-development`). Published names
outnumber folders because three recipes are split pkgbases:

- `rocm-llvm` (c): nine outputs — `rocm-llvm`, `rocm-llvm-libs`, `rocm-mlir-libs`,
  `rocm-llvm-tools`, `rocm-llvm-headers`, `rocm-llvm-static`, `rocm-flang`,
  `rocm-device-libs` and `comgr`. Keep its `epoch`; several outputs pin
  `rocm-llvm=$epoch:...` in `depends`.
- `hip-runtime` (c): `hip-runtime-amd` and `hip-runtime-nvidia`. The recipe carries
  `cuda` in `makedepends` for the NVIDIA output, so it plans `cuda` even for an
  AMD-only run.
- `rocm-hip-sdk` (d): seven outputs — `rocm-hip-sdk`, `rocm-hip-libraries`,
  `rocm-hip-runtime`, `rocm-opencl-sdk`, `rocm-language-runtime`, `rocm-ml-sdk`
  and `rocm-ml-libraries` — that consumers install as meta packages. Read each
  recipe's `pkgname=()` array for the exact outputs; treat the pkgbase as one unit.

`rocm-language-runtime` exists twice: as the empty stub recipe in `devario-core`
and as an output of `rocm-hip-sdk` in `devario-development`. Both publish the same
package name; the stub keeps a provider in `devario-core` independent of the SDK
split. A wave that touches either must retire one provider or keep both at the
same version — two providers at different versions is the failure shape to avoid.

`roc-toolkit` (`devario-libs`) shares the name prefix and is not part of the stack:
it is the audio streaming toolkit. Every scoping command below excludes it.

Most recipes are derived from Arch's packaging repositories; the maintainer headers
and the `DEVARIO-UPSTREAM.json` files (where present) record the Arch snapshot each
was forked from. Some pieces move deliberately rather than by mechanical re-sync:
`rocmlir` is a local package with no Arch counterpart (its README records how its
consumers pin it), `rocm-toolchain` packages the Arch maintainer's
`rocm-supported-gfx` helper, and `hiprt` tracks its own upstream stream with local
adaptations. Plan those packages explicitly at each wave.

## Release streams

Two upstream tag schemes appear in the tree; recipes can mix them at once.

| Scheme | Tag | Source shape |
| --- | --- | --- |
| ROCm monorepo tags | `rocm-X.Y.Z` | `archive/refs/tags/rocm-$pkgver.tar.gz` or `git+…#tag=rocm-$pkgver` against ROCm repositories (`rocm-systems`, `rocm-libraries`, `llvm-project`, `AMDMIGraphX`, `rocMLIR` and component repos) |
| TheRock releases | `therock-X.Y` | per-library tarballs on `ROCm/rocm-libraries` GitHub releases, `releases/download/therock-$pkgver/<pkg>.tar.gz` (composable-kernel's is `composablekernel.tar.gz`), or `git+…#tag=therock-$pkgver` |

Packages moved between the schemes at different times, so the stack can sit at mixed
versions. A wave's target is what Arch `extra` carries per package (also check
`extra-testing`), not one number applied blindly. Arch is not uniform either:
`hiprt` follows its own upstream stream (`GPUOpen-LibrariesAndSDKs/HIPRT`) with
hash-suffixed tags; `rocm-toolchain` tracks `v`-prefixed tags; and Arch's rocMLIR
packaging (`migraphx`, `miopen-hip`) has changed across releases, so read Arch's
current recipe and the local READMEs before planning those reworks.

Version watches differ. Some recipes ship `.nvchecker.toml` (watching `therock-*`
tags on `rocm-libraries` or `rocm-systems`, `rocm-*` tags on `AMDMIGraphX`, TheRock
GitHub releases, or `v` tags for `rocm-toolchain`); others have none and follow
Arch, or are pinned by their consumers (`rocmlir`). Read the recipe's source and
`.nvchecker.toml` instead of assuming one watch.

No recipe in the stack uses `.sig` sources or `validpgpkeys` today; checksums carry
integrity (a few auxiliary git sources use `SKIP`), so a bump normally needs no
keyring work. If a recipe adds a signature, follow the keyring handling in AGENTS.md.

In-stack dependencies are mostly bare names. Check any `>=` floors when re-syncing
(the tree currently has one, `rocthrust` on `rocprim`); update them when Arch's
target recipe changes them. The real gate on a bump is publication: dependencies
resolve from the published signed repositories, not the build queue.

## 1. Scope the wave

```sh
# stack members and the versions currently in the tree
grep -rlE '^pkg(base|name)=(rocm|hip|roc|hsa|miopen|rccl|composable|migraphx|python-tensile)' \
  --include=PKGBUILD devario-core devario-libs devario-development |
  sort | xargs grep -H -E '^pkg(ver|rel)=' | grep -v roc-toolkit

# what is published (read-only API: 60 requests/minute, honour Retry-After on 429)
for repo in devario-core devario-libs devario-development; do
  curl -s "https://repo.seafoam-labs.org/api/v1/packages?repository=$repo" |
    python3 -c 'import sys,json,re
for p in json.load(sys.stdin):
    if re.match(r"(rocm|hip|roc|hsa|miopen|rccl|composable|migraphx|python-tensile)", p["name"]) and p["name"] != "roc-toolkit":
        print(p["repositoryId"], p["name"], p["version"])'
done | sort

# Arch's current version per package (check extra and extra-testing)
pkg=rocblas
curl -s "https://gitlab.archlinux.org/archlinux/packaging/packages/$pkg/-/raw/main/PKGBUILD" |
  grep -E '^pkg(ver|rel)='

# does the target TheRock release exist, and carry per-library tarballs?
release=therock-X.Y
curl -s "https://api.github.com/repos/ROCm/rocm-libraries/releases/tags/$release" |
  python3 -c 'import sys,json;d=json.load(sys.stdin);print(d.get("tag_name"), len(d.get("assets", [])), "assets")'
```

The wave is the set of members below the target version; members already at the target
drop out of the pending set and can publish ahead of the rest. Decide explicitly for
packages that do not move mechanically: local `rocmlir` and the consumers that pin it
(`migraphx`, `miopen-hip`), `hiprt` (own stream), `rocm-toolchain` (usually static),
and the duplicate `rocm-language-runtime` providers. Read Arch's target recipe and
the local READMEs before committing to a plan for them.

A library output can have a recipe here and still be unpublished; the published
`rocm-hip-sdk` meta package then depends on names nothing provides, its worker plan
fails `IncompleteDependencyPlan`, and the package is uninstallable at install time too.
[DEPENDENCY-BUILDS.md](DEPENDENCY-BUILDS.md) tracks those rows — "recipe present,
output unpublished" — and publishing, not editing, is what closes them.

## 2. Edit the recipes

A bump changes four things and nothing else:

1. `pkgver=...` — use the plain version from Arch's recipe; do not paste the
   `rocm-` or `therock-` tag prefix.
2. `pkgrel=1`, reset even when the old release carried a higher `pkgrel`. Local
   fixes carried by old pkgrels are not inherited by a re-sync; re-apply them (see
   below).
3. `source=()` where the upstream shape changed. Diff the local recipe against
   Arch's current one, take source/array changes (for example monorepo git tags
   moving to TheRock release tarballs), then re-apply the local adaptations.
4. The checksum arrays — let the tool fetch and hash; never copy checksums from a
   table.

Then refresh the adjacent `.SRCINFO` per recipe. From the package directory,
`--updpkgsums` prompts (default No), so pipe `y`; it rewrites the PKGBUILD checksums
**and** regenerates `.SRCINFO` in place:

```sh
cd devario-libs/rocblas
printf 'y\n' | shelly build --updpkgsums PKGBUILD
# metadata-only edits with no source change: prints to stdout only
printf 'y\n' | shelly build --makesrcinfo PKGBUILD > .SRCINFO
```

Commit one recipe per commit, subject `<repo>/<pkg>: update to <new>`.

### Carry the local adaptations

The tree carries changes that a plain re-sync to Arch would drop. Before committing
a bumped recipe, diff it against Arch and check the local adaptations are still
there (update this list when a workaround is dropped or replaced):

- `rocblas`: the gfx103X/gfx115X cherry-picks in `prepare()`; the bundled Tensile
  (`Tensile_DIR`, `Tensile_ROOT`, `PYTHONPATH`); `BUILD_WITH_HIPBLASLT=OFF`;
  `ROCM_PATH=/opt/rocm`; `!strip`.
- `rocm-llvm`: keep its existing `epoch` and the
  `0001-compiler-rt-sanitizer-Remove-linux-scc.h.patch`.
- `miopen-hip`: the pinned `frugally-deep` version (`_fdeep_ver`, upstream issue
  3588), the `MIFin` and `half` sources, `rocmlir` as makedepend with
  `rocMLIR_DIR`, its license copies, test removal, `!lto` and the `ROCM_PATH`
  export.
- `migraphx`: the hipBLASLt guard patch, `rocmlir` as makedepend with `rocMLIR_DIR`
  plus license copies, disabled tests, Python bindings, Composable Kernel and
  hipBLASLt integration, LTO (`options=(!lto)`), and the `ROCM_PATH`/`PATH` exports.
- `hipblaslt`: the retained patch set, `HIPBLASLT_ENABLE_ROCROLLER=OFF`, and the
  minimal concrete RDNA3/RDNA4 target list.
- `hip-runtime`: both outputs; `cuda` stays in `makedepends` for the NVIDIA output.
- `rocm-language-runtime`: the `devario-core` stub stays empty; if both providers
  remain, keep its version aligned with the `rocm-hip-sdk` twin.
- `DEVARIO-UPSTREAM.json`: refresh it when a recipe is re-synced from a new Arch
  snapshot.

Shelly's build shell does not source `/etc/profile.d/rocm.sh`, so recipes that
invoke `amdclang`/`hipcc` need `PATH="/opt/rocm/bin:$PATH"` and often
`ROCM_PATH=/opt/rocm` in `build()` (and `PATH` in `package()` when CMake
regenerates compiler paths); keep the HIP `-fcf-protection=none` workaround where
the recipe already carries it.

### GPU targets: few, and generic

Device code compiles once per GPU target, and compile time scales with the target
list. The hard limit is the builder: Remora aborts a Shelly build after 5 hours
(`ShellyPackageBuilder.BuildTimeout`), records `TimedOut`, and treats the failure
as transient, so an over-long build is retried rather than finishing. The local
`scripts/build_recipe.py` lane has no such timeout, so a local build passing does
not make a worker build safe. A full `$(rocm-supported-gfx)` list (the
`rocm-toolchain` helper prints the current supported targets, dozens of concrete
GPU architectures) produces multi-hour builds that exceed or crowd the ceiling.

The tree's policy is therefore a few generic targets:

- `gfx11-generic` covers RDNA3 (gfx1100-1103, gfx1150-1153); `gfx12-generic` covers
  RDNA4 (gfx1200/1201). Use `gfx11-generic;gfx12-generic` where a recipe supports
  both generic targets (for example `migraphx`, `miopen-hip`, `rccl`, `rocrand`,
  `rocsparse`).

- A recipe that does not support both may use one generic target (`rocsolver` and
  `composable-kernel` use `gfx11-generic`), or, where generic targets are not
  accepted, the smallest concrete RDNA3/RDNA4 set (`hipblaslt`).

- Audit every recipe that compiles device code:

  ```sh
  grep -rlE '^pkg(base|name)=(rocm|hip|roc|hsa|miopen|rccl|composable|migraphx|python-tensile)' \
    --include=PKGBUILD devario-core devario-libs devario-development |
    grep -v roc-toolkit |
    xargs grep -nE '(GPU_TARGETS|AMDGPU_TARGETS|GPU_ARCHS)=' |
    grep -vE ':[0-9]+:[[:space:]]*#'
  ```

  Any recipe still passing `$(rocm-supported-gfx)` or a full multi-architecture list
  must be narrowed during the import, not left for the worker to time out on. Check
  which CMake variable the recipe uses (`GPU_TARGETS`, `AMDGPU_TARGETS`,
  `GPU_ARCHS`); a recipe that builds no device code needs no list.

- The trade is device code: narrowing drops the baked kernels outside the generic
  families (gfx9, gfx10, and any newer targets absent from the generic set). Build
  time dominates, so the trade is accepted; widening the list back pays it in build
  hours.

- Keep `rocm-toolchain` a makedepend wherever `rocm-supported-gfx` is still called,
  and re-check the target list after every re-sync from Arch: Arch recipes carry the
  full list.

## 3. Publication order

The builder resolves dependencies from the published signed repositories, not from the
build queue. A dependent can only build once its dependencies are **published** at the
new version, so finish a tier (build, publish, refresh metadata) before starting the
next; a half-published wave leaves the repositories with mixed old/new sets. Inside a
tier the packages are independent and can build in parallel in separate roots.

Reference tiers for the current graph; recompute after recipe edits. Names are
`devario-libs` unless marked `(c)` for `devario-core` or `(d)` for `devario-development`:

| Tier | Packages |
| --- | --- |
| 0 | `rocm-core` (c), `rocm-toolchain` (d), `python-tensile` (l) |
| 1 | `rocm-cmake` (c) |
| 2 | `rocm-llvm` (c), `hipblas-common` (l), `rocprofiler-register` (c) |
| 3 | `hipify-clang` (c), `hsa-rocr` (c) |
| 4 | `rocm-language-runtime` (c), `rocm-opencl-runtime` (l), `rocm-smi-lib` (c), `rocminfo` (c) |
| 5 | `hip-runtime` (c) |
| 6 | `composable-kernel` (l), `hiprt` (l), `rccl` (c), `rocfft` (l), `rocmlir` (l), `rocprim` (l), `rocrand` (l), `roctracer` (l) |
| 7 | `hipcub` (l), `hipfft` (l), `hiprand` (l), `rocblas` (l), `rocthrust` (l) |
| 8 | `rocsparse` (l) |
| 9 | `hipsparse` (l), `rocsolver` (l) |
| 10 | `hipblas` (l), `hipsolver` (l), `rocalution` (l) |
| 11 | `hipblaslt` (l) |
| 12 | `miopen-hip` (l) |
| 13 | `migraphx` (l), `rocm-hip-sdk` (d) |

A critical path through the tiers (other tier dependencies such as
`composable-kernel`, `rocmlir` and `rocrand` must also be published before
`miopen-hip`):

```text
rocm-core, rocm-toolchain -> rocm-cmake -> rocm-llvm
  -> rocprofiler-register, hsa-rocr -> rocminfo -> hip-runtime
  -> roctracer, rocprim -> rocblas -> rocsparse -> hipsparse, rocsolver
  -> hipblas -> hipblaslt -> miopen-hip -> migraphx -> rocm-hip-sdk
```

`rocm-hip-sdk` is last and is the wave's payoff: its plan and its install closure only
close once every library its outputs depend on is published.

The tiers include `depends`, `makedepends` and `_…_depends` helper arrays; they omit
`checkdepends` because `rocm-cmake`'s checks need a published `rocm-llvm` while
`rocm-llvm` makedepends on `rocm-cmake`. Regenerate the tiers from the recipes. Split
outputs map to their pkgbase, so a dependency on `comgr` tiers against `rocm-llvm`:

```sh
python3 - <<'EOF'
import os, re
prefixes = ('rocm','hip','roc','hsa','miopen','rccl','composable','migraphx','python-tensile')
members = {}
for root in ('devario-core', 'devario-libs', 'devario-development'):
    for d in sorted(os.listdir(root)):
        f = os.path.join(root, d, 'PKGBUILD')
        if not os.path.isfile(f) or d == 'roc-toolkit': continue
        text = open(f).read()
        m = re.search(r'^pkgname=(\S+)', text, re.M)
        if m and m.group(1).strip("'\"()").startswith(prefixes):
            members[d] = text
out2folder = {}
for d, text in members.items():
    m = re.search(r'^pkgname=\((.*?)\)', text, re.S | re.M)
    outs = {t for t in re.findall(r'[A-Za-z0-9._+-]+', m.group(1))} if m else \
           {re.search(r'^pkgname=(\S+)', text, re.M).group(1).strip("'\"()")}
    for o in outs: out2folder[o] = d
pkgs = {}
for d, text in members.items():
    deps = set()
    for m in re.finditer(r'^\s*(?:_[A-Za-z0-9_]+_)?(?:make)?depends\+?=\((.*?)\)', text, re.S | re.M):
        for tok in re.findall(r'[A-Za-z0-9._+-]+', m.group(1)):
            tgt = out2folder.get(tok, tok if tok in members else None)
            if tgt and tgt != d: deps.add(tgt)
    pkgs[d] = deps
tier = 0
while pkgs:
    ready = sorted(p for p, dd in pkgs.items() if not (dd & set(pkgs)))
    if not ready:
        print('CYCLE among:', sorted(pkgs)); break
    print(f'Tier {tier}: ' + ', '.join(ready))
    for p in ready: pkgs.pop(p)
    tier += 1
EOF
```

The graph is acyclic. A reported cycle means a recipe edit introduced one; resolve it
before building, or keep working seeds for that group and publish it as a unit.

Split pkgbases build once and publish all their outputs together: `rocm-llvm`'s `comgr`
and `rocm-device-libs` are depended on by `rocm-language-runtime`, `miopen-hip` and
others, so publishing only the `rocm-llvm` leaf leaves those plans short;
`rocm-hip-sdk`'s seven outputs are one unit.

Build times are dominated by compiler and device-code stages; start the long pole of
each tier first and check Remora's `BuildJobs` history for current durations. A
narrowed `composable-kernel` `gfx11-generic` build has run close to 4 h; the compiler
and device-heavy recipes (`rocm-llvm`, `rocmlir`, `rocblas`, `composable-kernel`,
`hipblaslt`, `miopen-hip`) are the ones to watch. `rocmlir`'s fat `librockCompiler.a`
stage builds once and is linked by `migraphx` and `miopen-hip`; a `migraphx` pkgrel
bump must not rebuild it (see its README). Build the early chain with `--no-check`:
`rocm-cmake`'s checks need a published `rocm-llvm`. Separately, `hip-runtime` plans
`cuda` even for AMD-only runs because its NVIDIA output is in `makedepends`.

## 4. Build

```sh
scripts/build_recipe.py --review-only devario-libs/rocblas          # inspect findings
scripts/build_recipe.py -s devario-core/rocm-core devario-development/rocm-toolchain devario-libs/python-tensile
scripts/build_recipe.py -s -l devario-libs/rocblas devario-libs/rocsparse …
```

- `-s` is needed on the default container backend: the stack's `makedepends` go far
  beyond the base image (`hip-runtime` needs `python-cppheaderparser`, `rocblas` and
  `hipblaslt` need Fortran and Python modules, `rocm-llvm` pulls a toolchain set),
  and build deps do not persist between runs. Nspawn roots provision their own
  dependencies and ignore `-s`.
- `-l` installs each built package into the container, so a tier can chain in one
  run without waiting for publication. It is unavailable with nspawn.
- Recipes with security findings are declined unless `--accept-review`, which reviews
  first and pins the build to the reviewed digest.
- Artifacts land in `/var/tmp/devario-recipe-out/<recipe>`, outside the checkout; no
  `src/`, `pkg/` or archives may appear in the repository (AGENTS.md).
- The container backend cannot run `--isolated` or dependency plans; `--backend nspawn`
  uses the host `shelly build --isolated`, needs an interactive elevator and refuses
  `--install`. A local build has no 5 h timeout, so keep the worker's 5 h ceiling
  from §2 in mind.
- A package that cannot be built locally can be imported as an unchanged Arch archive
  with `scripts/import_arch_binary.py` (used as a temporary measure for some packages;
  see the recipe README and the script's profiles). It publishes Arch's build, so the
  published dependencies must be compatible, and Remora's DB state and mirror sync
  are updated separately.

## 5. Package for bulk upload

One `.tar.gz` per (repository, tier), created outside the checkout:

```sh
ver=X.Y  # replace with the release being packaged
out=/var/tmp/rocm-$ver; mkdir -p "$out"
tar czf "$out/rocm-$ver-t7-devario-libs.tar.gz" -C devario-libs \
  hipcub hipfft hiprand rocblas rocthrust
tar czf "$out/rocm-$ver-t13-devario-libs.tar.gz" -C devario-libs migraphx
tar czf "$out/rocm-$ver-t13-devario-development.tar.gz" -C devario-development rocm-hip-sdk
```

The bulk-upload intake rules are shared with KDE; see
[KDE-VERSION-BUMPS.md](KDE-VERSION-BUMPS.md) section 5 — members are `<pkg>/PKGBUILD`
plus support files, dot-prefixed entries (including `.SRCINFO`) are dropped so keep
`.SRCINFO` current in the repository regardless, per-batch caps, one archive per
upload, batches are not atomic, and package names must match catalog rows. ROCm
additions:

- Split pkgbases travel as their folder; the upload enqueues per output, so publish all
  outputs of `rocm-llvm`, `hip-runtime` and `rocm-hip-sdk` together.
- Uploading `rocm-hip-sdk` also publishes the `devario-development`
  `rocm-language-runtime` output; keep it aligned with the `devario-core` stub or
  retire one provider.
- Gate: upload tier N+1 only after tier N has built, published and had its metadata
  refreshed, because the next tier's dependencies resolve against the published
  repositories.

## 6. Verify and finish

- Published versions: the three-repository sweep from §1, or
  `GET /api/v1/packages?repository=…&name=…` for one package. Build download links from
  each row's `downloadUrl`, not from `architecture`.
- If both `rocm-language-runtime` providers are kept, confirm both repositories show
  the same version.
- The wave is closed when the SDK meta packages' depends all resolve: re-check the
  [DEPENDENCY-BUILDS.md](DEPENDENCY-BUILDS.md) rows the wave was meant to close, and
  retry the worker plan that started it.
- Hygiene: no `src/`, `pkg/`, source archives or extracted trees left in recipe
  directories; `git status` clean after the commits.
- Repository tooling, if touched: `just check` and `just test`.
- Consumers outside the stack keep their satisfied dependencies and are not part of this
  order; whether they need rebuilds for ABI reasons is their own question.
- Delete the temporary wave doc once the wave ships; keep this reference.
