"""Generate climate-like but random weather for three synthetic sites.

**Invented data.** Each site has a monthly climate (mean temperature, diurnal
range, precipitation total and wet days) set roughly like northern Japan,
the Kanto plain and northern Kyushu; the monthly values are rounded and only
approximately follow public 1991-2020 climate normals. Daily weather is drawn
from a simple stochastic generator with a fixed seed, so the files are
reproducible. Use them to try the model on realistic-looking seasons; the
results say nothing about any real field or year.

Generator (per site, one 365-day year):
- temperature: daily mean from a smooth fit of the monthly means plus an AR(1)
  anomaly (sd 2.2 K, lag-1 correlation 0.7); Tmax/Tmin from the monthly
  diurnal range, narrower on wet days;
- precipitation: two-state Markov chain for wet days matching the monthly
  wet-day count, gamma amounts rescaled to the monthly total;
- shortwave: top-of-atmosphere radiation x transmissivity (dry 0.55, wet 0.30,
  with noise);
- humidity: dew point a little below Tmin (more on dry days), converted to
  specific humidity, never above saturation;
- wind: lognormal around the site mean; pressure: station value plus noise.

    python examples/synthetic_sites/make_sites.py
"""
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from matcro_point.checks import extraterrestrial_radiation, saturation_specific_humidity  # noqa: E402

YEAR = 2001
SEED = 20261124
MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)

# name: latitude, longitude, monthly mean T (degC), monthly precipitation (mm),
# wet days per month, diurnal range (K), wind (m/s), pressure (Pa), soil, planting day
SITES = {
    'north': (43.0, 141.5,
              (-3.5, -3.0, 1.0, 7.0, 12.5, 16.5, 20.5, 22.0, 18.0, 11.5, 5.0, -1.0),
              (110, 90, 80, 55, 55, 60, 90, 125, 140, 110, 115, 115),
              (18, 15, 14, 10, 9, 8, 10, 11, 12, 13, 16, 18), 8.0, 3.5, 100800.0, 5, 140),
    'central': (36.0, 140.0,
                (4.0, 5.0, 8.5, 13.5, 18.0, 21.5, 25.0, 26.0, 22.5, 17.0, 11.0, 6.0),
                (55, 55, 110, 120, 130, 160, 150, 140, 190, 180, 90, 55),
                (5, 6, 10, 10, 11, 13, 12, 9, 12, 11, 8, 5), 9.0, 2.8, 101100.0, 9, 160),
    'south': (33.6, 130.4,
              (6.5, 7.5, 10.5, 15.0, 19.5, 23.0, 27.0, 28.0, 24.5, 19.5, 14.0, 9.0),
              (70, 70, 105, 120, 135, 250, 290, 200, 170, 90, 90, 65),
              (10, 9, 11, 10, 10, 13, 12, 10, 10, 7, 8, 9), 7.5, 2.8, 101200.0, 9, 170),
}


def daily_from_monthly(values):
    """Smooth 365-day curve through monthly means (3-harmonic least-squares fit)."""
    mid = np.cumsum(MONTH_DAYS) - np.array(MONTH_DAYS) / 2.0
    def basis(day):
        cols = [np.ones_like(day)]
        for k in (1, 2, 3):
            cols += [np.cos(2 * np.pi * k * day / 365.0), np.sin(2 * np.pi * k * day / 365.0)]
        return np.column_stack(cols)
    coef = np.linalg.lstsq(basis(mid), np.asarray(values, float), rcond=None)[0]
    return basis(np.arange(1, 366, dtype=float)) @ coef


def month_of_day():
    return np.repeat(np.arange(12), MONTH_DAYS)


def generate(name, rng):
    lat, lon, tmean_m, prc_m, wet_m, dtr, wind, pressure, soil, planting = SITES[name]
    month = month_of_day()
    # Wet days: Markov chain with persistence; p(wet) from the monthly wet-day count.
    p_wet = np.array(wet_m, float)[month] / np.array(MONTH_DAYS, float)[month]
    wet = np.zeros(365, bool)
    for d in range(365):
        p = p_wet[d]
        if d and wet[d - 1]:
            p = min(0.95, p + 0.25 * (1 - p))
        elif d:
            p = max(0.02, p - 0.25 * p)
        wet[d] = rng.random() < p
    amount = np.where(wet, rng.gamma(0.8, 1.0, 365), 0.0)
    prc = np.zeros(365)
    for m in range(12):
        days = month == m
        total = amount[days].sum()
        if total > 0:
            prc[days] = amount[days] * prc_m[m] / total
    # Temperature with persistent anomalies.
    anomaly = np.zeros(365)
    for d in range(1, 365):
        anomaly[d] = 0.7 * anomaly[d - 1] + rng.normal(0, 2.2 * math.sqrt(1 - 0.49))
    tmean = daily_from_monthly(tmean_m) + anomaly
    rng_dtr = dtr * np.where(wet, 0.65, 1.1) * rng.uniform(0.85, 1.15, 365)
    tmax, tmin = tmean + rng_dtr / 2, tmean - rng_dtr / 2
    # Radiation from the top of the atmosphere.
    ra = extraterrestrial_radiation(lat, np.arange(1, 366))
    trans = np.clip(np.where(wet, 0.30, 0.55) + rng.normal(0, 0.07, 365), 0.08, 0.75)
    rsd = ra * trans
    # Humidity from a dew point below Tmin, capped below saturation at Tmin.
    dew = tmin - np.where(wet, 0.5, 2.5) - rng.uniform(0, 1.5, 365)
    prs = pressure + rng.normal(0, 600, 365)
    shm = np.minimum(saturation_specific_humidity(dew + 273.15, prs),
                     0.98 * saturation_specific_humidity(tmin + 273.15, prs))
    wnd = wind * rng.lognormal(0, 0.3, 365)
    return lat, lon, soil, planting, np.column_stack([tmean, tmax, tmin, prc, rsd, shm, wnd, prs])


def write_site(folder, lat, lon, soil, planting, weather):
    folder.mkdir(parents=True, exist_ok=True)
    rows = ['year,doy,TMP,TMX,TMN,PRC,RSD,SHM,WND,PRS,OZN']
    for d in range(365):
        values = weather[d]
        rows.append('%d,%d,%.2f,%.2f,%.2f,%.1f,%.2f,%.5f,%.2f,%.0f,0.0' % ((YEAR, d + 1) + tuple(values)))
    (folder / 'meteo.csv').write_text('\n'.join(rows) + '\n', encoding='utf-8')
    (folder / 'site.csv').write_text('PLT,HVT,GDDm,SOIL,NFERT,LND,Vsat\n%d,330,36000,%d,30,1,0\n'
                                     % (planting, soil), encoding='utf-8')
    (folder / ('co2_%d.txt' % YEAR)).write_text('410.0\n', encoding='utf-8')
    setting = [('STYR', YEAR), ('ENYR', YEAR), ('STDOY', 1), ('ENDOY', 365),
               ('WEST', '%.4f' % (lon - 0.25)), ('WERES', '0.5'), ('SOUTH', '%.4f' % (lat - 0.25)),
               ('NSRES', '0.5'), ('IRR', 0), ('CRP_Name', 'Soybeans'), ('WND_HGT', '10.0'),
               ('TMP_ADD', '273.15'), ('TMX_ADD', '273.15'), ('TMN_ADD', '273.15'),
               ('PRC_MUL', repr(1 / 86400.0)), ('RSD_MUL', repr(1e6 / 86400.0))]
    (folder / 'setting.txt').write_text('\n'.join('%-15s%s' % kv for kv in setting) + '\n', encoding='utf-8')


def main():
    rng = np.random.default_rng(SEED)
    for name in ('north', 'central', 'south'):
        lat, lon, soil, planting, weather = generate(name, rng)
        write_site(HERE / name, lat, lon, soil, planting, weather)
        print('%-8s mean T %.1f C, rain %.0f mm, mean RSD %.1f MJ, wet days %d' % (
            name, weather[:, 0].mean(), weather[:, 3].sum(), weather[:, 4].mean(), (weather[:, 3] > 0).sum()))


if __name__ == '__main__':
    main()
