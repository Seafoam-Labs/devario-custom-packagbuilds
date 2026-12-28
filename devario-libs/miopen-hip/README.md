# MIOpen packaging notes

The recipe tracks ROCm 10.2, package release 2. It uses the `therock-10.2`
MIOpen release tarball, the matching `half` tarball, and the pinned
`frugally-deep` version `0.15.31`. Tests are removed during preparation because
they require an AMD GPU, and LTO remains disabled.

MIOpen 10.2 makes `MIOPEN_USE_MLIR` optional and disables it by default. This
recipe explicitly keeps that backend off; the standalone `rocmlir` recipe and
its `rocMLIR_DIR` integration have been retired. CK remains enabled through the
separate `composable-kernel` package. MIOpen uses the concrete RDNA3/RDNA4 set
`gfx1100`, `gfx1101`, `gfx1102`, `gfx1151`, `gfx1200`, and `gfx1201`, matching
the concrete names required by its CK plugin loader. CK itself builds the single
`gfx11-generic` target to stay within the builder timeout, covering RDNA3 only.

The build and package stages export `/opt/rocm/bin` on `PATH` and set
`ROCM_PATH=/opt/rocm` for Shelly. The recipe also retains the 10.2 settings for
standalone dependency fetching, per-architecture CK archives, and the LLVM
offload tools.

A native worker build and publication are still required. Validation should
include representative model compilation and inference on the retained GPUs;
this recipe update alone does not establish runtime compatibility.
