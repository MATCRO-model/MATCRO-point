# MATCRO-runner

Build and run single-point simulations of the MATCRO crop model
([Masutomi et al., 2016](https://gmd.copernicus.org/articles/9/4133/2016/);
[Yusara et al., 2025](https://gmd.copernicus.org/articles/18/8801/2025/)) on a
laptop or a server, from Python or the command line, without NetCDF-Fortran.

> Status: 0.1, Soybeans verified on Windows with Intel ifx and with gfortran
> (WinLibs GCC 16.2). Linux and macOS builds are supported by the code but not
> yet verified.

**You need your own copy of the MATCRO source code; this repository does not
contain it.** At build time the runner reads your `SRC/`, checks that it is a
revision whose extraction rules have been reviewed, generates a small Fortran
entry from your `MATCRO.f90`, and compiles it together with your unchanged
science modules into one shared library. Generated code and libraries stay in
a build directory outside this repository.

## Using it with an AI assistant

Tell your assistant to read [AGENTS.md](AGENTS.md) and say what you want to
simulate. Every command prints JSON, and [docs/outputs.md](docs/outputs.md)
defines every output column, so assistants can run and analyse results without
guessing.

## Quick start

Requirements: Python 3.8+ with NumPy, and a Fortran compiler: gfortran (any
platform, the only choice on macOS), or Intel ifx / ifort (Windows, Linux).
See [docs/compilers.md](docs/compilers.md).

```bash
git clone https://github.com/MATCRO-model/MATCRO-runner.git
cd MATCRO-runner
python -m matcro_runner check-source --matcro-src /path/to/MATCRO-developmental
python -m matcro_runner build --matcro-src /path/to/MATCRO-developmental --compiler gfortran
python -m matcro_runner selftest --build <build_dir printed above> \
    --params /path/to/MATCRO-developmental/PRM/Soybeans.txt
```

Try the synthetic example ([examples/synthetic_station](examples/synthetic_station/README.md);
invented weather, for checking the setup and learning the input format):

```bash
python examples/synthetic_station/run_example.py --build <build_dir>     --params /path/to/MATCRO-developmental/PRM/Soybeans.txt
```

From Python:

```python
from matcro_runner.kernel import Kernel
from matcro_runner.params import CropParameters
from matcro_runner.point import PointCase, run_point

kernel = Kernel(build_dir)
params = CropParameters.read('PRM/Soybeans.txt', kernel.parameter_names)
case = PointCase(year=2019, latitude=33.80, longitude=130.61, forcing=forcing_365x9,
                 soil_class=3, planting_doy=145, harvest_doy=365, thermal_requirement=36000,
                 nitrogen_kg_ha=20, params=params.copy(SLWX=3.0), co2_ppm=410)
result = run_point(kernel, case)
result.summary(); result.harvests; result.write_csv('daily.csv')
```

`Kernel.run` also takes many points at once (arrays of shape `(n, ...)`), a
start/end model day, and a saved state to continue from.

## What is checked

- `check-source`: normalized SHA256 of each file in `SRC/` (line endings do not
  matter) against [reviewed_sources.json](matcro_runner/reviewed_sources.json),
  and whether every extraction anchor still matches.
- `selftest`: on a synthetic point, stopping early, resuming, recording
  diagnostics and hiding future weather must all reproduce the full run exactly.
- Reference comparisons for each reviewed revision are summarized in
  [docs/verification.md](docs/verification.md).

When MATCRO changes, follow [docs/upgrading.md](docs/upgrading.md).

## Layout

| Path | Contents |
|---|---|
| `matcro_runner/source.py` | Find and fingerprint your MATCRO source; reviewed revisions |
| `matcro_runner/generate.py` | Extraction rules that generate the native entry, and read-only diagnostic hooks |
| `matcro_runner/fortran/diagnostics.f90` | Diagnostic recorder (runner code, no MATCRO code) |
| `matcro_runner/compilers.py`, `build.py` | Compiler discovery, flags, build directories and records |
| `matcro_runner/kernel.py` | Raw array interface to the library |
| `matcro_runner/point.py`, `params.py` | `PointCase`, `run_point`, daily tables, crop parameter files |
| `matcro_runner/formats/station_csv.py` | Station folders (`meteo.csv`, `site.csv`, setting file) |
| `examples/synthetic_station/` | Invented weather in the station-folder format, run script, expected results |
| `docs/` | Inputs, outputs, compilers, upgrading, verification |
| `tests/` | `python -m unittest discover -s tests -t .` |

## License

MIT for this repository's code. MATCRO itself is not included and keeps its
own terms.
