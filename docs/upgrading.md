# When MATCRO changes

MATCRO-point extracts the point/day/hour loop from `MATCRO.f90` and inserts
read-only recorder calls into `SUB_CROP.f90`. Science modules are compiled
unchanged, in module dependency order (new modules are picked up; a module that
needs `SUB_IO.f90` or NetCDF stops the build). Both MATCRO layouts are read:
`src/` with `include/param.inc`, and a single `SRC/`. Two guards stop an
unnoticed change:

1. `reviewed_sources.json` lists, for each reviewed revision, the normalized
   SHA256 of every file and an *extraction fingerprint*: a hash of everything the
   generator takes from `MATCRO.f90` (the daily loop, declarations, crop-parameter
   list, initial state and outputs, and the run-time process switches with their
   values and defaults; comment lines and spacing ignored).
   - All files equal a reviewed revision: status `reviewed`.
   - Only the fingerprint equals: status `science_modified`. Science modules (or
     parts of the main program the generator does not use, such as I/O or
     OpenMP directives) were changed, as on research branches. The build is
     allowed; the changed files are stored in the build record and in every run
     summary. Interface changes of modules called from the loop fail at compile
     time. `SUB_IO.f90` is not compiled, so changes there have no effect.
   - Otherwise: `unreviewed`, refused unless `--allow-unreviewed`.
2. `generate.py` requires each anchor statement it relies on; a missing or
   duplicated anchor raises `SourceChanged` naming it. It also checks that the
   carried state, its initial values, the crop-parameter list (from the `RDPRM`
   call), output initial values and the driver contract (eligibility, day range,
   cell centre) are what MATCRO-point expects, that every logical variable the
   loop reads is either a process switch (an environment variable mapped by
   `SELECT CASE`, passed in from Python) or an optional MATCRO output
   (`LEN_TRIM(<environment value>) > 0`, always off here), and that every other
   variable the loop reads is set in the loop, by the generated entry or by its
   declaration (a variable MATCRO sets only before the loop would otherwise
   compile and stay unset).

Passing both guards is not proof of equivalence; the reference comparison is.
The last check is a text analysis: it treats every argument of a CALL as
possibly set there, so a variable that is set before the loop and only passed
to a subroutine is not caught.

## Automatic watch

`.github/workflows/matcro-watch.yml` checks every new commit of the MATCRO
repository within about an hour (`scripts/matcro_watch.py check`: check-source,
build, selftest) and keeps one issue labelled `matcro-watch` open while there is
a problem:

| Outcome | Meaning | Issue / run |
|---|---|---|
| `compatible` | `reviewed` or `science_modified`, build and selftest pass | issue closed |
| `needs_review` | extracted code changed (`unreviewed`), build and selftest pass | issue opened or updated; the run fails once per new change |
| `incompatible` | generator rule, source layout, parameter file, compilation or selftest fails | issue opened or updated; the run fails |

Run the same check locally on any checkout:

```bash
python scripts/matcro_watch.py check --matcro-src <MATCRO checkout> --compiler gfortran
```

The report and the issue contain commits, file names and rule names, never
MATCRO code; for a compilation failure, build locally to see the log.

## Procedure

1. `git diff <reviewed commit>..<new commit> -- src include` (older layout:
   `-- SRC`) in your MATCRO checkout and classify the change:

   | Change | What to review |
   |---|---|
   | Science module body, same interface | Usually nothing here; rebuild and compare |
   | Module arguments | Calls inside the extracted loop come from MATCRO automatically; check the diagnostic hooks in `generate.instrument` |
   | New module file | Compiled automatically in dependency order; it must not need NetCDF |
   | Main loop, initialization, carried state, call order | `generate.py` rules and `schema.STATE_*`; the build record layout follows |
   | New process switch or output option | Read from `MATCRO.f90` if it follows the existing pattern; otherwise extend `generate.process_switches` / `output_options` |
   | New variable set before the loop and read in it | Stops generation; extend the generator to set it |
   | New crop parameter | Picked up from `RDPRM`; check parameter files and `params.py` |
   | Only I/O or logging in the main program | Confirm the extracted loop is unaffected |

2. `python -m matcro_point check-source --matcro-src <new>`; fix rules if needed.
3. Build with `--allow-unreviewed`, run `selftest`, and compare against the
   previous reviewed build and an original MATCRO executable on the same cases
   (the comparison scripts used so far are described in `verification.md`).
   With process switches, compare the default settings and each switch flipped.
4. Add the new revision to `reviewed_sources.json` (id, commit, date, notes on
   what was compared, file hashes from `check-source`, `extraction_sha256`),
   bump `GENERATOR_VERSION` if the rules changed, and record the comparison in
   `verification.md`. Keep old entries so older builds stay reproducible. The
   watch then reports the revision, and later science-only commits based on it,
   as `compatible`.
