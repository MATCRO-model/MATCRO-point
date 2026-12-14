# Verification record

## Generator 3 (2026-12-14): MATCRO layout, process switches, new guards

Generator 3 reads the `src/` + `include/` layout, compiles modules in dependency
order, passes MATCRO's run-time process switches in from Python and switches
MATCRO's own point outputs off, inserts hooks after whole (continued) CALL
statements, and refuses loops that read variables set only before the loop.

1. **main-4e7c079 with generator 3 against generator 2**, ifx 2026.1.1: the
   selftest case (two parameter sets), the three synthetic sites and the
   synthetic station, with diagnostics and the hourly record: every daily state,
   hourly step, output, diagnostic period, event and season carry is
   **bit-identical**. The extraction fingerprint of `main-4e7c079` is unchanged.
2. **MATCRO `afa2248` (MATCRO-model/MATCRO main, 2026-12-14), not reviewed.**
   Generator rules match; builds with ifx 2026.1.1 and gfortran 16.2.0 (WinLibs);
   `selftest` passes with both, including the two process-switch checks; ifx
   and gfortran agree to 1.4e-12 relative on the six cases above (default
   switches). **Not yet compared with the original MATCRO program**, so it is not
   in `reviewed_sources.json`: builds need `--allow-unreviewed` and the watch
   reports `needs_review`. Science changed against `main-4e7c079` even with all
   switches off (yields of the cases above differ by up to 65 %), so the
   previous reviewed build is no reference for it.
3. Simulated MATCRO changes (copies of `afa2248`) are reported by
   `scripts/matcro_watch.py check` as `incompatible`: a new logical variable read
   in the loop and a new real variable set only before the loop (generator
   rules), a syntax error in a science module and an extra argument in the SOIL
   call (compilation).

## main-4e7c079 (2026-11-24, MATCRO-point 0.1.0, generators 1 and 2)

Runner built on Windows 11 with Intel ifx 2026.1.1 and with gfortran 16.2.0
(WinLibs r2, UCRT), default flags.

1. **Against an earlier ifx point kernel** (same compiler and flags, generated
   from an older checkout whose science files differ only by OpenMP directives
   and one unused assignment). Identical inputs for one grid cell, a partial
   season (model days 145–220) and a full season with harvest (145–364): final
   state, all daily states, yield outputs, daily thermal diagnostics and all
   written recorder fields were **bit-identical**.
2. **Against the original MATCRO program built with gfortran 16.1** (MSYS2,
   `-O2 -ffree-line-length-none -fcheck=bounds -fbacktrace`, with a CSV reader and
   read-only trace calls). 26 single-year station experiments, two parameter
   sets (SLWX 2.5 and 3.5), model days from `STDOY`: largest relative difference
   **1.4e-11** in yield (limited by the 11 digits printed in the reference files),
   **2.4e-11** across all outputs, and in the compared day-end states (DVS, LAI,
   organ pools, reserves, height, rooting depth, crop state at harvest) **below
   1e-14 for SLWX 2.5 and below 3e-13 for SLWX 3.5** (largest in the small
   reserve pool WAR).
   SLN was not compared: the reference trace records it before it is updated in
   the step, MATCRO-point at day end.
   The gfortran build gives the same output bounds; day-end states below 5e-15
   (SLWX 2.5) and 9e-14 (SLWX 3.5).
3. **ifx build against gfortran build of MATCRO-point**, same 26 experiments: not
   bit-identical; largest relative difference 1.7e-14 (daily GPP/RSP), below
   1e-14 in every day-end state, 1e-15 in yield.
4. `selftest` and the test suite pass with both builds.
5. A gfortran debug build (`-O0 -fcheck=all -finit-real=snan -finit-integer=-77777`)
   gave results bit-identical to the normal build on all 26 experiments: no
   uninitialized value or out-of-bounds access affects the results.
6. Generator 2 (adds the optional hourly record) gives results bit-identical to
   generator 1 with both compilers (52 runs: daily states, outputs, diagnostics).

Not yet verified: Linux, macOS, irrigation,
multi-year runs and crops other than Soybeans. The reference inputs and outputs
are research data and are not part of this repository.
