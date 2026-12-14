# Outputs

`run_point` returns a `PointResult`:

- `columns`: ordered dict of NumPy arrays, one value per simulated model day
  (`write_csv`, `to_pandas`, `rows` give the same table);
- `harvests`: list of `{slot, yld, laimx, sic, sih}` for every completed harvest;
- `events`: planting, emergence, flowering, seed filling, allocation and
  senescence transitions and harvest, each with the crop state at that step;
- `summary()`: key dates, yields, the process switch settings used
  (`processes`; `{}` for MATCRO revisions without switches) and provenance
  (package version, MATCRO commit and reviewed id, compiler, input SHA256).

## Daily table

All state columns are the **day-end** value after the last hourly step.

| Column | Unit | Meaning |
|---|---|---|
| `model_doy` | day | Model day 1..365 |
| `PLT`, `EMR`, `FLW` | flag | Planted, emerged, flowered (0/1) |
| `DVS` | 1 | Development stage; reset to 0 after harvest |
| `aGDH` | degree hour | Accumulated thermal time |
| `LAI` | m2 m-2 | Leaf area index |
| `WLF`, `WST`, `WSO`, `WRT` | kg ha-1 | Leaf, stem, storage organ, root (model organ basis) |
| `WAR`, `WIR` | kg ha-1 | Easily available reserve, stem starch reserve |
| `WDL` | kg ha-1 | Dead leaf |
| `WSH` | kg ha-1 | Weight of shoot (MATCRO internal pool) |
| `HGT`, `ROT` | m | Canopy height, rooting depth |
| `SLN` | g m-2 leaf | Leaf nitrogen per unit leaf area |
| `CDI`, `HDI` | 1 | Cold and hot damage indices (accumulators) |
| `NHED` | day | Days in the heat-sensitive heading window |
| `TAVE`, `TMAX` | K | Model-calculated daily mean and maximum temperature |
| `WSTRS` | 1 | Water stress factor at day end (lower is stronger stress) |
| `WSL_1`..`WSL_5` | m3 m-3 | Soil water by layer |
| `YLDn` | slot | Index of the next harvest slot |
| `aVD` | | Accumulated vernalization (used for Wheat/Barley) |
| `aO3FLX` | mmol O3 m-2 | Accumulated ozone uptake |

Diagnostic columns (NaN on days outside the growing season):

| Column | Unit | Meaning |
|---|---|---|
| `gpp_mol_m2`, `rsp_mol_m2` | mol CO2 m-2 day-1 | GPP and respiration integrated over emerged steps; ×12 for g C |
| `lai_integral` | day | ∫LAI dt over the day |
| `leaf_growth` … `stem_remobilized` | kg ha-1 day-1 | Growth and losses summed over steps. `leaf_loss` is MATCRO's regular leaf death; the extra self-shading loss (`MATCRO_SELF_SHADING=on`, LAI above 4) is not included, but it is in `WLF`/`WDL` |
| `*_share_*_mean` | 1 | Mean allocation shares over emerged steps |
| `wstrs_mean`, `wstrs_min` | 1 | Water stress over the day's steps |
| `temperature_min`, `temperature_max` | °C | Hourly reconstructed air temperature range |
| `gdd_daily`, `gdd_accumulated` | degree day | Effective thermal time |
| `forcing_*` | model units | The forcing that was used |

## Hourly table

`run_point(kernel, case, hourly=True)` then `result.hourly_columns()` or
`result.write_hourly_csv(path)`: one row per hourly step with `model_doy`,
`step` (1..24), `hour` (step midpoint, as MATCRO's `CALHOUR`), every carried
state variable after the step (same names as the daily table, plus
`TAVE5DAY_*`/`TMAX5DAY_*`), and the step values `step_TMP`, `step_PRC`,
`step_RSD`, `step_SHM`, `step_WND`, `step_PRS` (interpolated forcing) and
`step_GPP`, `step_RSP` (mol CO2 m-2 s-1), `step_TSP` (kg m-2 s-1). About 12 MB per
point-year in memory. The last step of each day equals the daily table.

## Caveats

- On the harvest day the day-end state is already reset; use the `harvest`
  event or `harvests` for the crop at harvest.
- `WSO` is not yield; `harvests[i]['yld']` applies MATCRO's harvest index and
  damage factors.
- Cumulative GPP−RSP is not yield or biomass.
- `laimx` (in-step maximum) can exceed the maximum of day-end `LAI`.
