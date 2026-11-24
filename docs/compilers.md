# Compilers

Choose the compiler with `--compiler gfortran|ifx|ifort|<full path>`, or set
`MATCRO_POINT_COMPILER` once (for example in `.bashrc` on a server). Without
either, `auto` works only when exactly one compiler is installed; with several it
stops and lists them, because the choice changes results slightly.
`python -m matcro_point compilers` lists what is installed. The compiler and
version are stored in every build record and reported in each run summary.

| Platform | Compiler | Install | Status |
|---|---|---|---|
| Windows | Intel ifx | oneAPI Fortran compiler + Visual Studio C++ build tools (linker). MATCRO-point loads `vcvars64.bat` and the compiler `vars.bat` itself. | verified |
| Windows | gfortran | A WinLibs GCC zip (github.com/brechtsanders/winlibs_mingw, UCRT x86_64, no installer: unzip and pass `mingw64/bin/gfortran.exe`), or MSYS2 `pacman -S mingw-w64-ucrt-x86_64-gcc-fortran` | verified (WinLibs GCC 16.2.0 r2) |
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

For the reviewed revision, ifx and gfortran builds of MATCRO-point were not
bit-identical but agreed to a relative difference below 2e-14 in every day-end
state and daily flux and 1e-15 in yield on 26 station experiments; see
[verification.md](verification.md). This is one comparison, not a
guarantee: measure again when you change compiler, version or flags.
