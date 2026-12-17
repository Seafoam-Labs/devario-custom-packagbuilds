# KDE version bumps

Reference for moving a KDE release family in this tree to a new upstream version:
what to edit, the order to build and publish in, and how to package the result for
bulk upload. It applies to any version, not to one wave. Per-wave state (pending
lists, checksums, job ids) belongs in a temporary plan doc that is deleted when the
wave ships; this file stays.

Related: [QT6-PUBLICATION-ORDER.md](QT6-PUBLICATION-ORDER.md) (the same gating pattern
for the Qt6 family KDE builds against), [AGENTS.md](../AGENTS.md) (`.SRCINFO`, checksums,
isolated builds, archive hygiene).

## Release streams

| Family | Group | Upstream | Tarballs | Version shape |
| --- | --- | --- | --- | --- |
| Frameworks 6 | `kf6` | `invent.kde.org/frameworks/<pkg>`, tag `v<pkgver>` | `stable/frameworks/${pkgver%.*}/<pkg>-<pkgver>.tar.xz{,.sig}` | `6.MINOR.PATCH`, a minor roughly monthly |
| Plasma | `plasma` | `invent.kde.org/plasma/<pkg>` | `stable/plasma/$_dirver/…`, `_dirver=$(echo $pkgver \| cut -d. -f1-3)` | follows Plasma releases |
| Gear apps | `kde-applications` (+ `kde-multimedia`, `kde-network`, …) | per-app project, e.g. `multimedia/kdenlive` | `stable/release-service/$pkgver/src/<pkg>-$pkgver.tar.xz{,.sig}` | `YY.MM.PATCH` |
| Frameworks 5 | `kf5` (`<pkg>5` names) | archived | `stable/frameworks/5.116/` redirects to `Attic/frameworks/5.116/` | frozen at 5.116.0; rebuilds, not bumps |

Tarball root is `https://download.kde.org/`. Every source URL derives its directory
from `pkgver`, so a version bump never edits `source=()`. The `kf6` recipes ship
`.nvchecker.toml` with `source = "manual"`: new versions are noticed from the release
announcement or the directory listing, not from nvchecker.

Frameworks tarballs are signed by the KDE release keys (David Faure, Nicolas Fella)
listed in `validpgpkeys`; recipes ship those keys as `keys/pgp/<fingerprint>.asc`,
sometimes alongside older ones. The isolated builder imports the shipped files, so a
bump normally needs no keyring work. A fingerprint that is not shipped is fetched with
`shelly keyring recv --user` before building.

## 1. Scope the wave

```sh
# family members and the version currently in the tree
grep -rl 'groups=(kf6)' --include=PKGBUILD . | sort | xargs grep -H '^pkgver='

# what is published (read-only API: 60 requests/minute, honour Retry-After on 429)
curl -s 'https://repo.seafoam-labs.org/api/v1/packages?group=kf6' |
  python3 -c 'import sys,json;[print(p["repositoryId"],p["name"],p["version"]) for p in json.load(sys.stdin)]'

# does the upstream tag exist?
curl -s 'https://invent.kde.org/api/v4/projects/frameworks%2Fkconfig/repository/tags?per_page=5' |
  python3 -c 'import sys,json;print([t["name"] for t in json.load(sys.stdin)])'

# are the tarballs published? (directory is major.minor)
curl -s https://download.kde.org/stable/frameworks/6.33/ | grep -o 'href="[^"]*tar.xz"'
```

The wave is the set of recipes below the target version; `kf6` currently holds 44
recipes (5 in `devario-core`, 39 in `devario-libs`). Recipes already at the target
drop out of the pending set, which can move their dependents a tier earlier.

Some family members lag by more than one minor. Decide explicitly whether they join
the wave: they usually carry plain (unfloored) in-family dependencies, so there are
no floors to rewrite, and their tier comes from the same graph.

## 2. Edit the recipes

A version bump changes four things and nothing else:

1. `pkgver=<new>`.
2. `pkgrel=1`, reset even when the old release had `pkgrel=2`.
3. In-family dependency floors `>=<old>` → `>=<new>`, in `depends` **and**
   `makedepends`. Plain in-family deps stay plain: several recipes deliberately carry
   them (`kcmutils`, `kcrash`, `kiconthemes`, `kimageformats`, `knewstuff`, `kwallet`,
   `qqc2-desktop-style`). `extra-cmake-modules` releases with the frameworks and is
   floored in most recipes; where it is plain, leave it plain unless the build needs
   the new ECM.
4. `sha256sums` for the new tarballs; the `.sig` entry stays `SKIP`.

`groups`, `source=()`, `validpgpkeys`, licenses and the build/package functions stay
as they are. A new upstream dependency, a changed soname or a new signing key is a
content change: review it on its own instead of smuggling it into a bump.

Bulk edit from the checkout root. Floors are quoted in these recipes, so the pattern
is exact (`6.32.0` → `6.33.0` shown as an example):

```sh
group=kf6 old=6.32.0 new=6.33.0
old_re=${old//./\\.}
for f in $(grep -rl "groups=($group)" --include=PKGBUILD .); do
  sed -i -E "s/^pkgver=.*/pkgver=$new/; s/^pkgrel=.*/pkgrel=1/; s/>=$old_re'/>=$new'/g" "$f"
done
git diff --stat
```

Read the diff: the floor pattern matches any quoted `>=<old>`, so confirm that no
out-of-family dependency happened to share that version.

Then refresh checksums and the adjacent `.SRCINFO` per recipe. `--updpkgsums` prompts
(default No), so pipe `y`; it rewrites the PKGBUILD checksums **and** regenerates
`.SRCINFO` in place:

```sh
printf 'y\n' | shelly build --updpkgsums devario-libs/kconfig/PKGBUILD
```

Let the tool fetch and hash the tarball rather than copying checksums from a table.
For metadata-only edits with no source change, use
`printf 'y\n' | shelly build --makesrcinfo PKGBUILD > .SRCINFO`; that one prints
to stdout only and does not write the adjacent file.

Commit one recipe per commit, subject `<repo>/<pkg>: update to <new>` (precedent:
`1f9c8883`, `7da0ddc5`). If an automation system also holds proposals for these
recipes, coordinate with its owner before approving them so the bump is not applied
twice, and keep its commit trailers off manual commits.

## 3. Publication order

In-family floors are `>=`, and the builder resolves dependencies from the published
signed repositories, not from the build queue. A dependent can only build once its
dependencies are **published** at the new version. So finish a tier (build, publish,
refresh metadata) before starting the next; a half-published wave leaves the
repositories with mixed old/new sets. Inside a tier the packages are independent and
can build in parallel in separate roots.

`extra-cmake-modules` is tier 0: every recipe makedepends on it, and it generates the
KF6 CMake files the whole family builds with.

Reference tiers for the current `kf6` graph; recompute after recipe edits. Names are
`devario-libs` unless marked `(c)` for `devario-core`:

| Tier | Packages |
| --- | --- |
| 0 | `extra-cmake-modules` (c) |
| 1 | `attica`, `breeze-icons`, `karchive`, `kcodecs`, `kconfig`, `kcoreaddons` (c), `kdbusaddons`, `kglobalaccel`, `kguiaddons`, `ki18n` (c), `kirigami`, `kitemmodels`, `kitemviews`, `kwidgetsaddons` (c), `kwindowsystem`, `prison`, `solid`, `sonnet` |
| 2 | `kbookmarks`, `kcolorscheme`, `kcompletion`, `kcrash` (c), `kdoctools`, `kfilemetadata`, `kimageformats`, `knotifications`, `syndication` |
| 3 | `kconfigwidgets`, `kiconthemes`, `kjobwidgets`, `kpackage`, `kservice`, `ksvg`, `ktextwidgets` |
| 4 | `kwallet`, `kxmlgui`, `qqc2-desktop-style` |
| 5 | `kio` |
| 6 | `kcmutils`, `knotifyconfig` |
| 7 | `knewstuff`, `purpose` |
| 8 | `frameworkintegration` |

The long pole, and the order that matters most when publishing serially:

```
extra-cmake-modules -> kconfig, kcoreaddons, ki18n, kwidgetsaddons
  -> kdoctools, knotifications -> kpackage, kservice -> kwallet, kxmlgui
  -> kio -> kcmutils -> knewstuff -> frameworkintegration
```

`knewstuff` sits behind `kcmutils` through a plain dependency, so the chain holds even
where no floor forces it. Everything off-chain can lag behind.

Regenerate the tiers from the recipes:

```sh
python3 - <<'EOF'
import os, re, subprocess
group = 'kf6'
files = subprocess.run(['grep', '-rl', f'groups=({group})', '--include=PKGBUILD', '.'],
                       capture_output=True, text=True).stdout.split()
names = {os.path.basename(os.path.dirname(f)) for f in files}
pkgs = {}
for f in files:
    name = os.path.basename(os.path.dirname(f))
    text = open(f).read()
    deps = set()
    for m in re.finditer(r'^(?:make)?depends\+?=\((.*?)\)', text, re.S | re.M):
        deps |= {d for d in re.findall(r'[a-z0-9._+-]+', m.group(1)) if d in names}
    deps.discard(name)
    pkgs[name] = deps
tier = 0
while pkgs:
    ready = sorted(p for p, d in pkgs.items() if not (d & pkgs.keys()))
    if not ready:
        print('CYCLE among:', sorted(pkgs)); break
    print(f'Tier {tier}: ' + ', '.join(ready))
    for p in ready:
        pkgs.pop(p)
    tier += 1
EOF
```

The graph is acyclic. A reported cycle means a recipe edit introduced one. Resolve
it before building, or keep working seeds for that group and publish it as a unit.

## 4. Build

```sh
scripts/build_recipe.py --review-only devario-libs/kconfig        # inspect findings
scripts/build_recipe.py -s devario-libs/kconfig devario-libs/karchive
scripts/build_recipe.py -s -l devario-libs/kconfig devario-libs/kconfigwidgets …
```

- `-s` is required: every recipe needs `makedepends` beyond the base image (cmake,
  doxygen, qt6-tools, pyside6, …) and build deps do not persist between runs.
- `-l` installs each built package into the container, so recipes listed in tier order
  can be chained in one run without waiting for publication.
- Recipes with security findings are declined unless `--accept-review`, which reviews
  first and pins the build to the reviewed digest.
- Artifacts land in `/var/tmp/devario-recipe-out/<recipe>`, outside the checkout.
- The container backend cannot run `--isolated` or dependency plans. `--backend
  nspawn` uses the host `shelly build --isolated`, needs an interactive elevator and
  refuses `--install`.

## 5. Package for bulk upload

One `.tar.gz` per (repository, tier), created outside the checkout:

```sh
new=6.33.0 out=/var/tmp/kde-$new; mkdir -p "$out"
tar czf "$out/kde-$new-t1-devario-core.tar.gz" -C devario-core kcoreaddons ki18n kwidgetsaddons
tar czf "$out/kde-$new-t1-devario-libs.tar.gz" -C devario-libs \
  attica breeze-icons karchive kcodecs kconfig kdbusaddons kglobalaccel kguiaddons \
  kirigami kitemmodels kitemviews kwindowsystem prison solid sonnet
```

Intake rules:

- Members are `<pkg>/PKGBUILD` plus support files. A single common top directory is
  stripped if present; otherwise each first-level directory is taken as a package.
  `tar czf … -C <repo> <pkgs…>` yields package directories directly.
- Dot-prefixed entries, including `.SRCINFO`, are dropped, so the upload consumes
  the PKGBUILD and its non-hidden support files (keys, licenses, patches). Keep
  `.SRCINFO` current in the repository regardless.
- Each package directory needs a non-empty `PKGBUILD` at its own level; no stray files
  at the archive root.
- Caps: ≤500 packages per batch, ≤4000 entries, ≤64 MiB per archive, ≤1 MiB per
  recipe, ≤1 GiB total content. Never tar a whole repository directory:
  `devario-libs` alone holds 1169 package directories.
- One archive per upload. The preview lists package rows and skips; committing
  enqueues per package. Each package is its own transaction, so a batch is **not**
  atomic and one failure never rolls back the others.
- Package names must match catalog rows.
- Gate: upload tier N+1 only after tier N has built, published and had its metadata
  refreshed, because the next tier's floors resolve against the published repositories.

## 6. Verify and finish

- Published versions: `GET /api/v1/packages?group=kf6`, or
  `?repository=…&name=…` for one package. Build download links from each row's
  `downloadUrl`, not from `architecture`: an `any` package lives under its
  `repoArchitecture`.
- Hygiene: no `src/`, `pkg/`, source archives or extracted trees left in recipe
  directories, even when `.gitignore` covers them; `git status` clean after the
  commits.
- Repository tooling, if touched: `just check` and `just test`.
- Consumers outside the family keep their satisfied floors and are not part of this
  order (`pearl-darkly-style`'s `kiconthemes>=6.10.0` / `kwindowsystem>=6.10.0`,
  `qtengine`'s `extra-cmake-modules>=5.102.0`). They may still need rebuilds for ABI
  reasons; see [ABI-BUILDS.md](ABI-BUILDS.md).
- Delete the temporary wave doc once the wave ships; keep this reference.
