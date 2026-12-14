# Japan 1-km example points (data not included)

Five soybean points, one per region, extracted from a Japan 1-km MATCRO input
set (`matcro_python_data`: mesh temperature, precipitation and radiation;
ERA5-Land humidity and pressure; wind; GGCMI calendar; soil, thermal time,
nitrogen; 2024 soybean candidate mask).

**The extracted data are not part of this repository.** The mesh weather is
subject to its provider's terms of use, which may not allow redistribution.
Run `extract_points.py` on your own copy; it writes the git-ignored `data/`
folder next to this file.

```bash
python examples/japan_1km_points/extract_points.py --data-root <matcro_python_data> --year 2019
python examples/run_folders.py --data examples/japan_1km_points/data --build <build dir> \
    --params <your MATCRO>/params/crop/Soybeans.txt
```

`extract_points.py` is also an example of a dataset adapter: it states the
reading rules for this layout (row direction per variable, CF versus day-of-year
time axes, 29 February skipped, mask required, nothing filled), and its output
goes through the same plausibility checks as any other input. For 2019 the
ERA5 pressure lacks 31 December, so the runs cover model days 1–364.

## Result for 2019

With MATCRO `main-4e7c079`, `PRM/Soybeans.txt` of that commit, CO2 411.77 ppm
from the input set (see `data/points.json`), ifx and gfortran builds (identical
to the digits shown):

| Point | Cell (lat, lon) | Planting | Flowering | Harvest | Yield (kg/ha) | Max LAI |
|---|---|---|---|---|---|---|
| hokkaido_iwamizawa | 43.204, 141.756 | 122 | 199 | 233 | 2289.4 | 5.99 |
| tohoku_akita | 39.754, 140.094 | 122 | 199 | 238 | 4260.1 | 6.29 |
| kanto_tsukuba | 36.013, 140.106 | 121 | 202 | 251 | 4752.8 | 6.07 |
| kinki_shiga | 35.121, 136.106 | 121 | 197 | 249 | 4440.8 | 5.51 |
| kyushu_fukuoka | 33.804, 130.606 | 145 | 214 | 262 | 3620.3 | 4.22 |

Days are model days. These are model outputs with default national inputs,
not observed or recommended yields. For the Fukuoka cell the extracted forcing,
soil class and thermal requirement were checked to be identical to an
independent reader of the same files.
