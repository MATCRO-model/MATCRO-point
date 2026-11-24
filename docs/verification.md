# Verification record

## main-4e7c079 (2026-11-24, runner 0.1.0, generator 1)

Runner built on Windows 11 with Intel ifx 2026.1.1, default flags.

1. **Against an earlier ifx point kernel** (same compiler and flags, generated
   from an older checkout whose science files differ only by OpenMP directives
   and one unused assignment). Identical inputs for one grid cell, a partial
   season (model days 145–220) and a full season with harvest (145–364): final
   state, all daily states, yield outputs, daily thermal diagnostics and all
   written recorder fields were **bit-identical**.
2. **Against the original MATCRO program built with gfortran 16.1** (MSYS2,
   `-O2 -ffree-line-length-none -fcheck=bounds -fbacktrace`, with a CSV reader and
   read-only trace calls). 26 single-year station experiments, two parameter
   sets, model days from `STDOY`: largest relative difference **1.4e-11** in yield
   (limited by the 11 digits printed in the reference files), **2.4e-11** across
   all outputs, and **below 1e-14** in every compared day-end state (DVS, LAI,
   organ pools, reserves, height, rooting depth) including the crop state at harvest.
   SLN was not compared: the reference trace records it before it is updated in
   the step, the runner at day end.
3. `selftest` passes (stop/resume/diagnostics/future-weather consistency).

Not yet verified: gfortran builds of the runner, Linux, macOS, irrigation,
multi-year runs and crops other than Soybeans. The reference inputs and outputs
are research data and are not part of this repository.
