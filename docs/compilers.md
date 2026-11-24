# Compilers

`--compiler auto` tries `gfortran`, `ifx`, `ifort` in that order. Name one
explicitly, or give a full path, when several are installed.

| Platform | Compiler | Install | Status |
|---|---|---|---|
| Windows | Intel ifx | oneAPI Fortran compiler + Visual Studio C++ build tools (linker). The runner loads `vcvars64.bat` and the compiler `vars.bat` itself. | verified |
| Windows | gfortran | MSYS2 `pacman -S mingw-w64-ucrt-x86_64-gcc-fortran`, or a WinLibs GCC zip; put its `bin` on PATH or pass the path | supported, not yet verified |
| Linux | gfortran | distribution package (`gfortran`) or `module load gcc` | supported, not yet verified |
| Linux | ifx / ifort | `module load` your Intel compiler; its runtime libraries must be on `LD_LIBRARY_PATH` when running | supported, not yet verified |
| macOS | gfortran | `brew install gcc` (provides `gfortran`) | supported, not yet verified |

Intel compilers are not available for macOS.

## Flags

| Compiler | Flags |
|---|---|
| gfortran | `-shared -O2 -ffree-line-length-none -fcheck=bounds -fbacktrace` (+ `-fPIC`, or static libgfortran/libgcc on Windows) |
| Intel, Windows | `/dll /O2 /fp:precise /check:bounds /traceback /libs:static` |
| Intel, Linux | `-shared -fPIC -O2 -fp-model precise -check bounds -traceback` |

`--no-bounds-check` removes the bounds checks for speed; it makes a separate
build. No fast-math or host-specific vectorization is used, to keep results
comparable across machines.

## How much do compilers differ?

For the reviewed revision, an ifx build of the runner matched a gfortran 16.1
build of the original MATCRO program to a relative difference below 1e-14 in
every day-end state and about 1e-11 in yield (the precision of the old output
files); see [verification.md](verification.md). This is one comparison, not a
guarantee: measure again when you change compiler, version or flags.
