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

## Station folders

`matcro_runner.formats.station_csv.load_case(folder, params)` reads
`meteo.csv`, `site.csv`, a MATCRO setting file and `co2_<year>.txt`, applying
each `*_MUL`/`*_ADD` from the setting file exactly as MATCRO does
(value × MUL + ADD in double precision).
