# Vulkan Headers

Packages [Khronos Vulkan-Headers](https://github.com/KhronosGroup/Vulkan-Headers/tree/v1.4.370)
at `1.4.370-1`, including C/C++ headers, the API registry, and the installed
`Vulkan::Headers` CMake target. This architecture-independent package has no
runtime dependencies. Compiled C++ modules and upstream tests are disabled in
the package build.

Build and install:

```sh
cd vulkan-headers
makepkg -si
```

Or build with Shelly from the repository root:

```sh
shelly build --review-only --json ./vulkan-headers/PKGBUILD
shelly build --isolated ./vulkan-headers/PKGBUILD
```

Use the installed target in CMake:

```cmake
find_package(VulkanHeaders CONFIG REQUIRED)
target_link_libraries(your_target PRIVATE Vulkan::Headers)
```

The headers do not supply the Vulkan loader library; applications calling Vulkan
entry points also need a loader, normally provided by `vulkan-icd-loader`.

## Version coordination

`VulkanHeadersConfigVersion.cmake` uses `SameMajorVersion`, which accepts an
installed package only when its version is greater than or equal to the one
requested. Khronos consumers request their own release
(`find_package(VulkanHeaders ${PROJECT_VERSION} CONFIG)`), so this package must
be published at or above every consumer in the stack before those consumers
build; `vulkan-utility-libraries` and `vulkan-validation-layers` both ask for the
SDK version they package.

Validated locally with Bash syntax checking, generated `.SRCINFO`, SHA-256 source
verification, and a complete makepkg build (dependency checks skipped). Upstream's
installed-package integration example also compiled successfully against the
staged package, resolving `Vulkan::Headers` and compiling its C and C++ consumers.
The 1.4.370 bump was verified by regenerating the checksum and `.SRCINFO`, then
configuring and building `vulkan-utility-libraries` 1.4.370 against the staged
install tree; the same build against the 1.4.369 tree reproduces the worker's
generate-time `Vulkan::Headers` failure. An isolated Shelly build has not been
run.
