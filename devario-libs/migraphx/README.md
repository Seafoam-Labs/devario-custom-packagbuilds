# MIGraphX packaging notes

The recipe tracks ROCm 10.2, package release 4. MIGraphX builds the pinned
`rocmlirTriton` commit `e0fd0dabcdf377ff32b331e1b116d7b7602867b4` inline and
installs it into the scratch dependency prefix. There is no standalone
`rocmlir` makedepend or `rocMLIR_DIR` lookup in `/opt/rocm`.

The recipe retains the local build policy: tests, Python bindings, Composable
Kernel integration, hipBLASLt integration, and LTO are disabled. Device code
uses `gfx11-generic` and `gfx12-generic`, covering the RDNA3 and RDNA4 families
without Arch's full architecture list. The build and package stages export
`/opt/rocm/bin` on `PATH` and set `ROCM_PATH=/opt/rocm` because Shelly does not
source `/etc/profile.d/rocm.sh`.

The former hipBLASLt guard patch is not needed: the ROCm 10.2 source already
contains the corresponding `MIGRAPHX_USE_HIPBLASLT` guard. The pinned MLIR
source and its LLVM notices are copied into the package license directory.

This recipe update does not itself prove a native build. The worker must build
and publish MIGraphX together with the rest of the ROCm 10.2 wave, then validate
the installed package with representative model compilation and inference.
