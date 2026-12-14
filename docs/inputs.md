# Inputs

A `PointCase` is one point and one year.

| Field | Meaning | MATCRO name |
|---|---|---|
| `year` | Simulation year (used for the yield slot and diagnostics) | `YEAR` |
| `latitude`, `longitude` | Degrees; latitude drives solar geometry | `LAT`, `LON` |
| `forcing` | `(365, 9)` daily values in model units, columns below | `IN*` arrays |
| `soil_class` | 1..11 | `SOILTXT` |
| `planting_doy`, `harvest_doy` | Model days | `PLTDOY`, `HVTDOY` |
| `thermal_requirement` | Maturity thermal time in **degree hours** | `GDHm` |
| `nitrogen_kg_ha` | Total nitrogen, kg N ha-1 | `NFERT` |
| `vsat` | Vernalization saturation (Wheat/Barley); 0 otherwise | `Vsat` |
| `params` | `CropParameters` or an array in RDPRM order | crop file |
| `co2_ppm` | Constant for the run | `CO2PPM` |
| `wind_height_m` | Reference height of the wind data | `WND_HGT` |
| `irrigation` | MATCRO `IRR` code (0 = rainfed) | `IRR` |
| `crop` | `Soybeans` (verified); `Rice`, `Wheat`, `Maize`, `Barley` unverified | `CRP_NAME` |
| `start_doy`, `end_doy` | Model days to simulate | `STDOY`, `ENDOY` |
| `processes` | Run-time process switches, `{name: value}`; empty = MATCRO defaults | `MATCRO_*` environment variables |

## Process switches

MATCRO revisions with run-time process switches (environment variables such as
`MATCRO_C3_LIMITATION`) expose them to MATCRO-point. The switch names, accepted
values and defaults are read from your `MATCRO.f90` at build time;
`python -m matcro_point build` prints them, and `Kernel.process_settings()`
returns the settings of a run. Use MATCRO's own names and values:

```python
case = PointCase(..., processes={'MATCRO_C3_LIMITATION': 'min', 'MATCRO_SELF_SHADING': 'off'})
```

`MATCRO_` may be left out, names are not case sensitive, and `True`/`False`
select the "on"/"off" setting. CLI: `run-station --process MATCRO_C3_LIMITATION=min`.
MATCRO-point never reads these environment variables, so a run depends only on
its inputs; the settings used are in the summary (`processes`). MATCRO's own
optional point output files and paired comparisons (`MATCRO_DAILY_*`,
`MATCRO_*_COMPARE`) are always off; MATCRO-point records the same quantities
itself. Revisions without switches (such as `main-4e7c079`) accept no
`processes`.

## Forcing columns (model units)

| Column | Unit | Common conversion from daily data |
|---|---|---|
| `TMP`, `TMX`, `TMN` | K | °C + 273.15 |
| `PRC` | kg m-2 s-1 | mm day-1 / 86400 |
| `RSD` | W m-2 | MJ m-2 day-1 × 1e6 / 86400 |
| `SHM` | kg kg-1 | specific humidity |
| `WND` | m s-1 | |
| `PRS` | Pa | |
| `OZN` | ppb | 0 if not used |

## Calendar and boundaries

- Model day d is row d-1; there is no 29 February. Map your dates explicitly.
- Only the simulated days must be finite, plus the hourly interpolation
  boundaries: the previous day's `TMX`/`TMN` and the next day's `TMN`.
  MATCRO treats day 365 of the same array as the previous day of day 1, and day
  1 as the next day of day 365.
- The run starts from MATCRO's initial state on `start_doy` (soil at field
  capacity for the soil class). MATCRO's own grid runs start on `STDOY`; to
  reproduce one, use the same day.
- `PLTDIF` in the crop parameter file shifts planting inside MATCRO. Set it to
  0 when `planting_doy` is already the actual planting day.
- Static validity follows MATCRO: `0 < soil < 12`, `GDHm > 0`, `NFERT > -1`; the
  Python layer additionally rejects negative nitrogen and missing forcing.

## Plausibility checks

`run_point` first runs `matcro_point.checks.check_case`, whatever the data
source. **Errors** stop the run (`InputError`; `checks=False` or CLI
`--skip-checks` overrides); **warnings** are returned in `result.warnings` and the
summary. `python -m matcro_point check-inputs --folder ... --params ...` runs the
checks alone.

| Code | Severity | Catches |
|---|---|---|
| `missing_*`, `range_*` | error (`range_SHM` below 0.1: warning) | missing values, values outside physical bounds |
| `units_TMP/PRC/RSD/PRS/SHM` | error | °C instead of K, mm/day, MJ m-2 day-1, hPa/kPa, g/kg |
| `tmax_below_tmin` | error | swapped columns |
| `radiation_above_top_of_atmosphere` | error | radiation larger than the sun can give at this latitude and day: wrong latitude, units or day order |
| `humidity_above_saturation` | warning | specific humidity above saturation at TMX on more than 2 % of days: a humidity conversion error upstream |
| `season_out_of_phase`, `radiation_out_of_phase` | warning | temperature or radiation not following the local seasonal / solar cycle (needs ≥300 days and abs(latitude) ≥ 20) |
| `tmean_outside_range`, `constant_TMP/RSD` | warning | inconsistent temperatures, fill values |
| `planting_outside_run`, `thermal_requirement_units`, `nitrogen_units` | warning | crop never planted, degree days instead of degree hours, unit slips |
| `pltdif_nonzero` | warning | PLTDIF in the crop file shifts planting again |

These are screening rules. They do not detect everything (for example, a
year with its days in reverse order looks seasonal near mid-year peaks), and an
unusual real climate can raise a warning.

## Station folders

`matcro_point.formats.station_csv.load_case(folder, params)` reads
`meteo.csv`, `site.csv`, a MATCRO setting file and `co2_<year>.txt`, applying
each `*_MUL`/`*_ADD` from the setting file exactly as MATCRO does
(value × MUL + ADD in double precision).
