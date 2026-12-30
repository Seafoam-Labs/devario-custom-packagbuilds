# hipBLASLt packaging notes

The recipe tracks ROCm 10.2, package release 3, using the `therock-10.2`
`rocm-libraries` git source. It retains the dependency-fetch and `<cstdint>`
patches, adds the 10.2 optional-OpenMP include patch, and keeps the local
`HIPBLASLT_ENABLE_ROCROLLER=OFF` setting to avoid the rocRoller build.

Device code is limited to the concrete RDNA3/RDNA4 set:

- `gfx1100`, `gfx1101`, `gfx1102`: RX 7000 discrete GPUs.
- `gfx1151`: Strix Halo.
- `gfx1200`, `gfx1201`: RX 9000 discrete GPUs.

Clients remain disabled. The old `rocroller-gcc16-noinline.patch` is not used by
the 10.2 recipe. The build and package stages export `/opt/rocm/bin` on `PATH`;
the build also sets `ROCM_PATH=/opt/rocm` for the HIP compiler and runtime.

The source and patch set must still be validated by a native worker build. This
update does not claim a successful full compile or runtime test.
