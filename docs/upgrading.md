# When MATCRO changes

MATCRO-point extracts the point/day/hour loop from `SRC/MATCRO.f90` and inserts
read-only recorder calls into `SUB_CROP.f90`. Science modules are compiled
unchanged. Two guards stop an unnoticed change:

1. `reviewed_sources.json` lists, for each reviewed revision, the normalized
   SHA256 of every file and an *extraction fingerprint*: a hash of everything the
   generator takes from `MATCRO.f90` (the daily loop, declarations, crop-parameter
   list, initial state and outputs; comment lines and spacing ignored).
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
   cell centre) are what MATCRO-point expects.

Passing both guards is not proof of equivalence; the reference comparison is.

## Procedure

1. `git diff <reviewed commit>..<new commit> -- SRC` in your MATCRO checkout and
   classify the change:

   | Change | What to review |
   |---|---|
   | Science module body, same interface | Usually nothing here; rebuild and compare |
   | Module arguments | Calls inside the extracted loop come from MATCRO automatically; check the diagnostic hooks in `generate.instrument` |
   | Main loop, initialization, carried state, call order | `generate.py` rules and `schema.STATE_*`; the build record layout follows |
   | New crop parameter | Picked up from `RDPRM`; check parameter files and `params.py` |
   | Only I/O or logging in the main program | Confirm the extracted loop is unaffected |

2. `python -m matcro_point check-source --matcro-src <new>`; fix rules if needed.
3. Build with `--allow-unreviewed`, run `selftest`, and compare against the
   previous reviewed build and an original MATCRO executable on the same cases
   (the comparison scripts used so far are described in `verification.md`).
4. Add the new revision to `reviewed_sources.json` (id, commit, date, notes on
   what was compared, file hashes from `check-source`), bump
   `GENERATOR_VERSION` if the rules changed, and record the comparison in
   `verification.md`. Keep old entries so older builds stay reproducible.
