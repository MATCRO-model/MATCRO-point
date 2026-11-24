"""Point cases stored as a folder of small text files.

Layout (one folder per experiment):
- ``meteo.csv``: header ``year,doy,TMP,TMX,TMN,PRC,RSD,SHM,WND,PRS,OZN``, one row
  per model day 1..365, values in the units named by the setting file;
- ``site.csv``: one row ``PLT,HVT,GDDm,SOIL,NFERT,LND,Vsat``;
- a 288-line MATCRO setting file (``setting_original.txt`` by default), from which
  this reader takes years, day range, grid cell, irrigation, crop name, wind
  height and every ``*_MUL``/``*_ADD`` unit conversion;
- ``co2_<year>.txt`` with one CO2 concentration in ppm.

Conversions follow MATCRO: model value = stored value * MUL + ADD, in double
precision. The cell centre follows the MATCRO main program:
LON = WEST + WERES - WERES/2, LAT = SOUTH + NSRES - NSRES/2 (single cell).
"""
import csv
from pathlib import Path

import numpy as np

from .. import schema
from ..params import CropParameters
from ..point import PointCase

# site.csv column -> (setting prefix, static name)
SITE = (('SOIL', 'SOIL'), ('PLT', 'PLT1'), ('HVT', 'HVT1'), ('GDDm', 'GDDm'), ('NFERT', 'NFERT'),
        ('Vsat', 'Vsat'))


def read_setting(path):
    """{label: value text} from a fixed-layout setting file (label in columns 1-15)."""
    values = {}
    for line in Path(path).read_text(encoding='utf-8-sig', errors='replace').splitlines():
        key = line[:15].strip()
        if key and key not in values:
            values[key] = line[15:].strip()
    return values


def _number(setting, key, default=None):
    text = setting.get(key, '')
    if text == '':
        if default is None:
            raise ValueError('Setting %s is missing' % key)
        return default
    return float(text.split()[0].replace('D', 'E').replace('d', 'e'))


def load_case(folder, params, setting=None, co2=None, names=None, label=None):
    """Build a PointCase from a station folder and a crop parameter file (or object)."""
    folder = Path(folder)
    setting = read_setting(setting or folder / 'setting_original.txt')
    year = int(_number(setting, 'STYR'))
    if int(_number(setting, 'ENYR')) != year:
        raise ValueError('Only single-year station settings are supported (STYR == ENYR)')
    forcing = np.full((schema.DAYS, len(schema.FORCING)), np.nan)
    with open(str(folder / 'meteo.csv'), newline='', encoding='utf-8-sig') as handle:
        for row in csv.DictReader(handle):
            doy = int(float(row['doy']))
            if not 1 <= doy <= schema.DAYS:
                continue
            for k, name in enumerate(schema.FORCING):
                value = row.get(name, '')
                if value not in ('', None):
                    forcing[doy - 1, k] = (float(value) * _number(setting, name + '_MUL', 1.0)
                                           + _number(setting, name + '_ADD', 0.0))
    with open(str(folder / 'site.csv'), newline='', encoding='utf-8-sig') as handle:
        site = next(csv.DictReader(handle))
    static = {}
    for column, prefix in SITE:
        raw = site.get(column, '')
        static[column] = 0.0 if raw in ('', None) else \
            float(raw) * _number(setting, prefix + '_MUL', 1.0) + _number(setting, prefix + '_ADD', 0.0)
    if 'LND' in site and float(site['LND']) <= 0:
        raise ValueError('site.csv LND <= 0: the point is masked out')
    west, weres = _number(setting, 'WEST'), _number(setting, 'WERES')
    south, nsres = _number(setting, 'SOUTH'), _number(setting, 'NSRES')
    longitude = west + weres * 1 - (weres / 2.0)
    latitude = south + nsres * 1 - (nsres / 2.0)
    if longitude > 180.0:
        longitude -= 360.0
    if co2 is None:
        co2_path = folder / ('co2_%d.txt' % year)
        co2 = float(co2_path.read_text(encoding='utf-8-sig').split()[0])
    if not isinstance(params, CropParameters):
        params = CropParameters.read(params, names)
    return PointCase(year=year, latitude=latitude, longitude=longitude, forcing=forcing,
                     soil_class=int(static['SOIL']), planting_doy=int(static['PLT']),
                     harvest_doy=int(static['HVT']), thermal_requirement=static['GDDm'],
                     nitrogen_kg_ha=static['NFERT'], vsat=static['Vsat'], params=params,
                     co2_ppm=co2, wind_height_m=_number(setting, 'WND_HGT'),
                     irrigation=int(_number(setting, 'IRR')), crop=setting.get('CRP_Name', 'Soybeans'),
                     start_doy=int(_number(setting, 'STDOY')), end_doy=int(_number(setting, 'ENDOY')),
                     label=label or folder.name)
