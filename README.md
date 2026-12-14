# MATCRO-point

Build and run single-point simulations of the MATCRO crop model
([Masutomi et al., 2016](https://gmd.copernicus.org/articles/9/4133/2016/);
[Yusara et al., 2025](https://gmd.copernicus.org/articles/18/8801/2025/)) on a
laptop or a server, from Python or the command line, without NetCDF-Fortran.

> Status: 0.1, Soybeans verified on Windows with Intel ifx and with gfortran
> (WinLibs GCC 16.2) for the reviewed revision `main-4e7c079`. The current
> MATCRO layout (`src/`, `include/`, `params/crop/`) and its run-time process
> switches are supported; that revision builds and passes `selftest` but has not
> yet been compared with the original MATCRO program (it is `unreviewed`, see
> [docs/verification.md](docs/verification.md)). Linux and macOS builds are
> supported by the code but not yet verified.

**You need your own copy of the MATCRO source code; this repository does not
contain it.** At build time MATCRO-point reads your `src/` and `include/` (or
`SRC/` in older checkouts), checks that it is a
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
git clone https://github.com/MATCRO-model/MATCRO-point.git
cd MATCRO-point
python -m matcro_point check-source --matcro-src /path/to/MATCRO
python -m matcro_point build --matcro-src /path/to/MATCRO --compiler gfortran
python -m matcro_point selftest --build <build_dir printed above> \
    --params /path/to/MATCRO/params/crop/Soybeans.txt
```

Try the synthetic example ([examples/synthetic_station](examples/synthetic_station/README.md);
invented weather, for checking the setup and learning the input format):

```bash
python examples/synthetic_station/run_example.py --build <build_dir> \
    --params /path/to/MATCRO/params/crop/Soybeans.txt
```

From Python:

```python
from matcro_point.kernel import Kernel
from matcro_point.params import CropParameters
from matcro_point.point import PointCase, run_point

kernel = Kernel(build_dir)
params = CropParameters.read('params/crop/Soybeans.txt', kernel.parameter_names)
case = PointCase(year=2019, latitude=33.80, longitude=130.61, forcing=forcing_365x9,
                 soil_class=3, planting_doy=145, harvest_doy=365, thermal_requirement=36000,
                 nitrogen_kg_ha=20, params=params.copy(SLWX=3.0), co2_ppm=410,
                 processes={'MATCRO_C3_LIMITATION': 'min'})   # optional; MATCRO defaults otherwise
result = run_point(kernel, case)
result.summary(); result.harvests; result.write_csv('daily.csv')
```

`Kernel.run` also takes many points at once (arrays of shape `(n, ...)`), a
start/end model day, and a saved state to continue from. The day-end state of
every day is always kept; `run_point(..., hourly=True)` (CLI `--hourly file.csv`)
also keeps every hourly step for debugging. Records above 2 GB per call are
refused with advice to run the points in chunks. MATCRO's run-time process
switches (`MATCRO_C3_LIMITATION`, `MATCRO_SELF_SHADING`, ...) are read from your
source and set per run with `processes` (CLI `--process NAME=VALUE`); the
environment variables themselves are not read ([docs/inputs.md](docs/inputs.md)).

## What is checked

- Every run first screens its inputs for unit mistakes, swapped columns,
  impossible radiation for the latitude, humidity above saturation, wrong
  seasonality and similar slips ([docs/inputs.md](docs/inputs.md)).

- `check-source`: compares your MATCRO source with
  [reviewed_sources.json](matcro_point/reviewed_sources.json) and reports
  `reviewed` (identical), `science_modified` (science modules changed, the main
  program code that is extracted is unchanged: builds, and results are labelled
  with the changed files) or `unreviewed` (refused). See docs/upgrading.md.
- `selftest`: on a synthetic point, stopping early, resuming, recording
  diagnostics and hiding future weather must all reproduce the full run exactly;
  process switches must reach the model.
- `matcro-watch`: a scheduled workflow checks every new MATCRO commit (build and
  selftest) and opens an issue when MATCRO-point is incompatible or needs review
  ([docs/upgrading.md](docs/upgrading.md#automatic-watch)).
- Reference comparisons for each reviewed revision are summarized in
  [docs/verification.md](docs/verification.md).

When MATCRO changes, follow [docs/upgrading.md](docs/upgrading.md).

## Layout

| Path | Contents |
|---|---|
| `matcro_point/source.py` | Find and fingerprint your MATCRO source; reviewed revisions |
| `matcro_point/generate.py` | Extraction rules that generate the native entry, and read-only diagnostic hooks |
| `matcro_point/fortran/diagnostics.f90` | Diagnostic recorder (this package's code, no MATCRO code) |
| `matcro_point/compilers.py`, `build.py` | Compiler discovery, flags, build directories and records |
| `matcro_point/kernel.py` | Raw array interface to the library |
| `matcro_point/point.py`, `params.py` | `PointCase`, `run_point`, daily tables, crop parameter files |
| `matcro_point/formats/station_csv.py` | Station folders (`meteo.csv`, `site.csv`, setting file) |
| `examples/synthetic_station/` | Smooth invented weather in the station-folder format, run script, expected results |
| `examples/synthetic_sites/` | Three random but climate-like invented sites (north, central, south Japan-like), expected results |
| `examples/run_folders.py` | Run every station folder in a directory and summarize |
| `examples/japan_1km_points/` | Adapter that extracts five real points from a Japan 1-km input set (data not included), run script, results |
| `docs/` | Inputs, outputs, compilers, upgrading, verification, publishing |
| `scripts/prepublish_check.py` | Scan for local paths, private words and copied MATCRO statements before publishing |
| `scripts/matcro_watch.py` | Compatibility check of a MATCRO checkout, and the issue it reports to |
| `.github/workflows/tests.yml` | CI: offline tests on Linux/macOS/Windows; build tests against MATCRO when an access secret is configured |
| `.github/workflows/matcro-watch.yml` | Hourly check of new MATCRO commits |
| `tests/` | `python -m unittest discover -s tests -t .` |

## License

MIT for this repository's code. MATCRO itself is not included and keeps its
own terms.
