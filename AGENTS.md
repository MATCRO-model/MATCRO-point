# Instructions for AI assistants

This repository builds the MATCRO crop model from the **user's own copy of the
MATCRO source** and runs single-point simulations. Reply in the user's language.

## Before running anything

1. Ask where the user's MATCRO checkout is (the folder containing `src/` and
   `include/`, or `SRC/` in older research repositories), which
   compiler they want (`python -m matcro_point compilers` lists them; pass
   `--compiler` or set `MATCRO_POINT_COMPILER` when there are several; macOS:
   gfortran only, see [docs/compilers.md](docs/compilers.md)) and where they want
   results written.
2. Run `python -m matcro_point check-source --matcro-src <path>` and report
   `status`. `reviewed`: go on. `science_modified`: go on, but tell the user which
   files differ (`changed_files`) and keep that in every result description.
   `unreviewed`: stop and explain; do not pass `--allow-unreviewed` unless the
   user is developing this tool and says so.
3. `build`, then `selftest` with the user's crop parameter file
   (`params/crop/<Crop>.txt`, older checkouts `PRM/<Crop>.txt`). Report the build
   directory, MATCRO commit and compiler; they belong in every result description.
4. To show the input format or confirm the setup, run
   `examples/synthetic_station/run_example.py` and compare with its README. Its
   weather is invented: never present its numbers as results about a place.
   `examples/synthetic_sites/` (three climate-like invented sites) is better for
   trying analyses; the same caveat applies.

## Running and reading results

- Inputs: [docs/inputs.md](docs/inputs.md). Outputs, units and caveats:
  [docs/outputs.md](docs/outputs.md). Read both before writing analysis code.
- Prefer the Python API (`matcro_point.point.run_point`, `Kernel.run` for many
  points) and keep each experiment's inputs, parameter changes and the summary
  JSON together, so the run can be repeated.
- To inspect a run step by step, use `run_point(..., hourly=True)`; for many
  points keep the default records off or run in chunks (see docs/outputs.md).
- Parameter changes: `CropParameters.copy(NAME=value)`. Names are the Fortran
  names in `kernel.parameter_names`; file labels also work.
- Process switches (MATCRO revisions that have them): `PointCase(...,
  processes={'MATCRO_C3_LIMITATION': 'min'})`, CLI `--process NAME=VALUE`;
  `kernel.process_settings()` lists names, values and defaults. Environment
  variables are not read. State the settings (`summary()['processes']`) with
  every result, and compare switch settings only within one build.

## Inputs from new data sources

Writing code that extracts a point from a gridded dataset is fine, but the
result must (1) pass `matcro_point.checks.check_case` without errors, with any
warnings explained to the user, and (2) be compared on one known point with an
existing, trusted extraction before it is used for experiments. `examples/japan_1km_points/extract_points.py` is a worked example of such an
adapter; its extracted data must not be committed. Typical silent
mistakes: latitude row order, time axis decoding, 29 February, units, masked
cells replaced by neighbours. Never turn checks off to make a run pass.

## Scientific guardrails (do not skip)

- Never edit the user's MATCRO source or input data. Never fill missing weather
  with zeros or copies; report it.
- Results differ slightly between compilers and flags. Compare scenarios only
  within one build; state the build when reporting.
- Model day d is day-of-year d of a 365-day year; there is no 29 February. Day 1's
  "previous day" is day 365 of the same forcing array (MATCRO behaviour).
- The cumulative GPP−RSP is not yield; `WSO` is the storage organ pool, and the
  harvested yield is `harvests[i]['yld']`.
- One-at-a-time scenario effects are not additive; do not sum them.
- Only Soybeans is verified. Other crops need `allow_unverified_crop=True`;
  say they are unverified.
- A model sensitivity is not an agronomic finding; say what was varied and
  which sites, years and parameter file were used.

## Developing this repository

Code in `matcro_point/` (Python 3.8+, NumPy only); tests:
`python -m unittest discover -s tests -t .` (set `MATCRO_SRC` to include build
tests). **Never commit MATCRO source, generated Fortran, libraries, input data,
observations, user names, host names or local paths**, and never put MATCRO code
in issues, CI logs or error messages (this repository is public). Generated
files belong in build directories only. When MATCRO changes, follow
[docs/upgrading.md](docs/upgrading.md); `scripts/matcro_watch.py check` runs the
compatibility check that the `matcro-watch` workflow runs for every new MATCRO
commit.
