"""Extract a few points of the Japan 1-km MATCRO input set into station folders.

This is a dataset adapter, written for one directory layout
(``matcro_python_data``: mesh_japan + ERA5 climate, management, mask). It is an
example of how such an adapter should look and be checked, not a general reader.
The data are not included in this repository: run this script on your own copy
(the output folder ``data/`` is git-ignored).

    python examples/japan_1km_points/extract_points.py --data-root <matcro_python_data> --year 2019

For each point it writes ``data/<name>/`` with meteo.csv (source units),
site.csv, setting.txt (unit conversions, cell, days) and co2_<year>.txt, and a
``data/points.json`` record of the chosen cells and source files.

Reading rules (as established for this dataset):
- latitude coordinates are sorted ascending; the physical row order of each
  variable is given by ``direction`` (SN or NS) below, not by its coordinates;
- mesh files have a CF time axis; ERA5 files have ``doy`` 1..N in the file year;
- model day d is the d-th day of a 365-day year: 29 February is skipped;
- the run ends on the last day before the first missing value (for 2019 the
  ERA5 pressure lacks 31 December, so days 1-364); later days are left empty;
- the nearest grid cell is used only if it is inside the soybean mask; otherwise
  the nearest masked cell within ``--search`` cells is taken and its distance
  recorded. No value is filled or interpolated.
"""
import argparse
import datetime
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent

# variable -> (relative path with {year}, NetCDF variable, row direction, source units, MUL, ADD)
CLIMATE = (
    ('TMP', 'climate/mesh_japan/TMP_mea/{year}_TMP_mea.nc', 'TMP_mea', 'SN', 'degC', 1.0, 273.15),
    ('TMX', 'climate/mesh_japan/TMP_max/{year}_TMP_max.nc', 'TMP_max', 'SN', 'degC', 1.0, 273.15),
    ('TMN', 'climate/mesh_japan/TMP_min/{year}_TMP_min.nc', 'TMP_min', 'SN', 'degC', 1.0, 273.15),
    ('PRC', 'climate/mesh_japan/APCP/{year}_APCP.nc', 'APCP', 'SN', 'mm/day', 1 / 86400.0, 0.0),
    ('RSD', 'climate/mesh_japan/GSR/{year}_GSR.nc', 'GSR', 'SN', 'MJ m-2 day-1', 1e6 / 86400.0, 0.0),
    ('SHM', 'climate/ERA5/HUSS/era5land_huss_japan_{year}.nc', 'huss', 'NS', 'kg kg-1', 1.0, 0.0),
    ('WND', 'climate/ERA5/WSD/hgmd_wsd_japan_{year}.nc', 'x', 'NS', 'm s-1', 1.0, 0.0),
    ('PRS', 'climate/ERA5/SP/era5land_sp_japan_{year}.nc', 'x', 'NS', 'Pa', 1.0, 0.0),
)
STATIC = (
    ('SOIL', 'management/SOIL/matcro_soil_japan_latflip.nc', 'texture_class', 'NS'),
    ('PLT', 'management/Calendar/ggcmi_soy_japan_rf.nc', 'planting_day', 'SN'),
    ('HVT', 'management/Calendar/ggcmi_soy_japan_rf.nc', 'maturity_day', 'SN'),
    ('GDDm', 'management/GDHm/GDHm_soy_japan.nc', 'gdh', 'SN'),
    ('NFERT', 'management/NFERT/nfert_soy_japan_1980_latflip.nc', 'fertl_c3nfx', 'NS'),
)
MASK = ('mask/Soybean_major_candidate_mask_2024.nc', 'mask', 'SN')
CO2 = 'management/CO2PPM/CO2PPM_user_interpolated_{year}.txt'
# Requested locations (roughly one per region); the nearest masked cell is used.
POINTS = (('hokkaido_iwamizawa', 43.20, 141.76), ('tohoku_akita', 39.72, 140.10),
          ('kanto_tsukuba', 36.05, 140.10), ('kinki_shiga', 35.12, 136.10),
          ('kyushu_fukuoka', 33.8041687011719, 130.606246948242))


class Grid(object):
    def __init__(self, path, variable, direction):
        from netCDF4 import Dataset
        self.path, self.variable, self.direction = path, variable, direction
        self.ds = Dataset(str(path))
        self.lat = np.sort(np.asarray(self.ds.variables['lat'][:], dtype=float))
        self.lon = np.asarray(self.ds.variables['lon'][:], dtype=float)

    def cell(self, lat, lon):
        return int(np.argmin(abs(self.lat - lat))), int(np.argmin(abs(self.lon - lon)))

    def row(self, south_row):
        return south_row if self.direction == 'SN' else len(self.lat) - 1 - south_row

    def values(self, south_row, col, indices=None):
        v = self.ds.variables[self.variable]
        r = self.row(south_row)
        index = tuple(r if d == 'lat' else col if d == 'lon' else (indices if indices is not None else 0)
                      for d in v.dimensions)
        return np.ma.asarray(v[index], dtype=float).filled(np.nan)

    def time_index(self, year, dates):
        """Record index of each date (CF time axis, or ERA5 doy 1..N of the file year)."""
        from netCDF4 import num2date
        v = self.ds.variables[self.variable]
        axis = [d for d in v.dimensions if d not in ('lat', 'lon')][0]
        clock = self.ds.variables[axis]
        units = getattr(clock, 'units', '')
        if 'since' in units:
            decoded = num2date(clock[:], units, calendar=getattr(clock, 'calendar', 'standard'))
            lookup = dict(((x.year, x.month, x.day), i) for i, x in enumerate(decoded))
        elif np.array_equal(clock[:], np.arange(1, len(clock) + 1)):
            lookup = dict((((datetime.date(year, 1, 1) + datetime.timedelta(i)).timetuple()[:3]), i)
                          for i in range(len(clock)))
        else:
            raise ValueError('Unknown time axis in %s' % self.path)
        return [lookup[(d.year, d.month, d.day)] for d in dates]

    def close(self):
        self.ds.close()


def model_dates(year):
    """365 dates: the year without 29 February."""
    dates, day = [], datetime.date(year, 1, 1)
    while day.year == year:
        if (day.month, day.day) != (2, 29):
            dates.append(day)
        day += datetime.timedelta(1)
    return dates


def choose_cell(mask, lat, lon, search):
    r0, c0 = mask.cell(lat, lon)
    best = None
    for dr in range(-search, search + 1):
        for dc in range(-search, search + 1):
            r, c = r0 + dr, c0 + dc
            if not (0 <= r < len(mask.lat) and 0 <= c < len(mask.lon)):
                continue
            value = mask.values(r, c)
            if np.isfinite(value) and value > 0:
                distance = math.hypot((mask.lat[r] - lat) * 111.0,
                                      (mask.lon[c] - lon) * 111.0 * math.cos(math.radians(lat)))
                if best is None or distance < best[2]:
                    best = (r, c, distance)
    return best


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data-root', required=True, help='the matcro_python_data directory')
    parser.add_argument('--year', type=int, default=2019)
    parser.add_argument('--out', default=str(HERE / 'data'))
    parser.add_argument('--search', type=int, default=5, help='cells to search for a masked cell')
    args = parser.parse_args()
    root, out, year = Path(args.data_root), Path(args.out), args.year
    out.mkdir(parents=True, exist_ok=True)
    mask = Grid(root / MASK[0], MASK[1], MASK[2])
    dates = model_dates(year)
    sources = {}
    record = {'year': year, 'calendar': '365 days, 29 February skipped', 'points': []}
    climate = dict((name, Grid(root / path.format(year=year), var, direction))
                   for name, path, var, direction, _, _, _ in CLIMATE)
    static = dict((name, Grid(root / path, var, direction)) for name, path, var, direction in STATIC)
    co2 = float((root / CO2.format(year=year)).read_text(encoding='utf-8-sig').split()[0])
    for name, lat, lon in POINTS:
        chosen = choose_cell(mask, lat, lon, args.search)
        if chosen is None:
            print('skip %s: no masked cell within %d cells' % (name, args.search), file=sys.stderr)
            continue
        r, c, distance = chosen
        cell_lat, cell_lon = float(mask.lat[r]), float(mask.lon[c])
        columns = {}
        for key, path, var, direction, units, mul, add in CLIMATE:
            grid = climate[key]
            sr, sc = grid.cell(cell_lat, cell_lon)
            if abs(grid.lat[sr] - cell_lat) > 2e-5 or abs(grid.lon[sc] - cell_lon) > 2e-5:
                raise ValueError('%s grid differs from the mask grid' % key)
            columns[key] = grid.values(sr, sc, grid.time_index(year, dates))
            sources[key] = {'file': path.format(year=year), 'variable': var, 'direction': direction,
                            'units': units}
        # Simulate from day 1 to the last day before the first gap; nothing is filled.
        finite = np.all([np.isfinite(columns[k]) for k, *_ in CLIMATE], axis=0)
        end_doy = int(np.argmin(finite)) if not finite.all() else 365
        gaps = [int(d) + 1 for d in np.flatnonzero(~finite)]
        if end_doy < 300 or any(g <= end_doy for g in gaps):
            print('skip %s: missing weather on model days %s' % (name, gaps[:10]), file=sys.stderr)
            continue
        site = {}
        for key, path, var, direction in STATIC:
            grid = static[key]
            sr, sc = grid.cell(cell_lat, cell_lon)
            site[key] = float(grid.values(sr, sc))
            sources[key] = {'file': path, 'variable': var, 'direction': direction}
        if not all(np.isfinite(v) for v in site.values()) or site['GDDm'] <= 0:
            print('skip %s: management data missing at the cell' % name, file=sys.stderr)
            continue
        folder = out / name
        folder.mkdir(parents=True, exist_ok=True)
        rows = ['year,doy,TMP,TMX,TMN,PRC,RSD,SHM,WND,PRS,OZN']
        for d in range(365):
            rows.append(','.join([str(year), str(d + 1)] +
                                 [repr(float(columns[k][d])) if np.isfinite(columns[k][d]) else ''
                                  for k, *_ in CLIMATE] + ['0.0']))
        (folder / 'meteo.csv').write_text('\n'.join(rows) + '\n', encoding='utf-8')
        (folder / 'site.csv').write_text('PLT,HVT,GDDm,SOIL,NFERT,LND,Vsat\n%d,%d,%r,%d,%r,1,0\n' % (
            int(site['PLT']), int(site['HVT']), site['GDDm'], int(site['SOIL']), site['NFERT']), encoding='utf-8')
        (folder / ('co2_%d.txt' % year)).write_text('%r\n' % co2, encoding='utf-8')
        res_lat = float(np.median(np.diff(mask.lat)))
        res_lon = float(np.median(np.diff(mask.lon)))
        setting = [('STYR', year), ('ENYR', year), ('STDOY', 1), ('ENDOY', end_doy),
                   ('WEST', repr(cell_lon - res_lon / 2)), ('WERES', repr(res_lon)),
                   ('SOUTH', repr(cell_lat - res_lat / 2)), ('NSRES', repr(res_lat)),
                   ('IRR', 0), ('CRP_Name', 'Soybeans'), ('WND_HGT', '10.0')]
        for key, _, _, _, _, mul, add in CLIMATE:
            if mul != 1.0:
                setting.append((key + '_MUL', repr(mul)))
            if add != 0.0:
                setting.append((key + '_ADD', repr(add)))
        (folder / 'setting.txt').write_text('\n'.join('%-15s%s' % kv for kv in setting) + '\n',
                                            encoding='utf-8')
        record['points'].append({'name': name, 'requested': [lat, lon], 'cell': [cell_lat, cell_lon],
                                 'distance_km': round(distance, 3), 'site': site, 'co2_ppm': co2,
                                 'end_doy': end_doy, 'missing_days': gaps})
        print('%-20s cell %.5f %.5f (%.2f km) PLT %d HVT %d soil %d, days 1-%d, missing %s' % (
            name, cell_lat, cell_lon, distance, site['PLT'], site['HVT'], site['SOIL'], end_doy, gaps))
    record['sources'] = sources
    record['co2_file'] = CO2.format(year=year)
    (out / 'points.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    for grid in list(climate.values()) + list(static.values()) + [mask]:
        grid.close()


if __name__ == '__main__':
    main()
