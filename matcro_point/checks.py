"""Plausibility checks of point inputs, independent of where the data came from.

They look for the mistakes that let a model run but make it wrong: unconverted
units, a flipped time axis or latitude row, fill values, Tmax below Tmin,
radiation above what the sun can deliver at that latitude, and a crop
parameter file that shifts planting. They are screening rules, not a quality
control of the data: a passing case can still be wrong, and an unusual but real
climate can trigger a warning.

Each finding is ``{'severity': 'error'|'warning', 'code': ..., 'message': ...}``.
``run_point`` refuses cases with errors unless ``checks=False``; warnings are
kept in ``result.warnings`` and in the summary.
"""
import math

import numpy as np

from . import schema

# Physical bounds in model units (generous; real data should sit well inside).
BOUNDS = {'TMP': (213.15, 333.15), 'TMX': (213.15, 338.15), 'TMN': (203.15, 328.15),
          'PRC': (0.0, 1000.0 / 86400.0), 'RSD': (0.0, 500.0), 'SHM': (0.0, 0.04),
          'WND': (0.0, 50.0), 'PRS': (45000.0, 110000.0), 'OZN': (0.0, 500.0)}
COLUMN = dict((name, i) for i, name in enumerate(schema.FORCING))


def extraterrestrial_radiation(latitude, doy):
    """Daily top-of-atmosphere shortwave, MJ m-2 day-1 (FAO-56 eq. 21)."""
    phi = math.radians(latitude)
    doy = np.asarray(doy, dtype=float)
    dr = 1 + 0.033 * np.cos(2 * np.pi * doy / 365.0)
    delta = 0.409 * np.sin(2 * np.pi * doy / 365.0 - 1.39)
    ws = np.arccos(np.clip(-math.tan(phi) * np.tan(delta), -1.0, 1.0))
    return 24 * 60 / np.pi * 0.0820 * dr * (ws * math.sin(phi) * np.sin(delta) +
                                             math.cos(phi) * np.cos(delta) * np.sin(ws))


def saturation_specific_humidity(temperature_k, pressure_pa):
    """kg/kg over water (Tetens / Bolton form)."""
    t = np.asarray(temperature_k, dtype=float) - 273.15
    p = np.asarray(pressure_pa, dtype=float)
    with np.errstate(all='ignore'):
        e = 611.2 * np.exp(17.67 * t / (t + 243.5))
        q = 0.622 * e / (p - 0.378 * e)
    return np.where(np.isfinite(q) & (q > 0), q, np.inf)


def _finding(out, severity, code, message):
    out.append({'severity': severity, 'code': code, 'message': message})


def _days(values):
    return ', '.join(str(int(d)) for d in values[:8]) + (' ...' if len(values) > 8 else '')


def check_forcing(forcing, latitude, start_doy=1, end_doy=365):
    """Findings for a (365, 9) forcing array in model units over start..end."""
    out = []
    forcing = np.asarray(forcing, dtype=float)
    days = np.arange(start_doy, end_doy + 1)
    window = forcing[days - 1]
    for name, (low, high) in BOUNDS.items():
        values = window[:, COLUMN[name]]
        missing = days[~np.isfinite(values)]
        if missing.size and name != 'OZN':
            _finding(out, 'error', 'missing_' + name, '%s missing on model days %s' % (name, _days(missing)))
        bad = days[np.isfinite(values) & ((values < low) | (values > high))]
        if bad.size:
            # Humidity just above the bound is implausible but not a unit error.
            severity = 'warning' if name == 'SHM' and np.nanmax(values) < 0.1 else 'error'
            _finding(out, severity, 'range_' + name, '%s outside %g..%g %s on model days %s'
                     % (name, low, high, schema.FORCING_UNITS[name], _days(bad)))
    t, tx, tn = (window[:, COLUMN[n]] for n in ('TMP', 'TMX', 'TMN'))
    # Unit mistakes give values far outside the bounds; name the likely cause.
    hints = (('TMP', lambda v: np.nanmedian(v) < 100, 'temperature looks like degC, expected K (add 273.15)'),
             ('PRC', lambda v: np.nanmax(v) > 1.0, 'precipitation looks like mm/day, expected kg m-2 s-1 (divide by 86400)'),
             ('RSD', lambda v: v.size >= 60 and 0 < np.nanmax(v) < 50, 'radiation looks like MJ m-2 day-1, expected W m-2 (x 1e6/86400)'),
             ('PRS', lambda v: np.nanmedian(v) < 2000, 'pressure looks like hPa or kPa, expected Pa'),
             ('SHM', lambda v: np.nanmax(v) > 1.0, 'specific humidity looks like g/kg, expected kg/kg'))
    for name, test, message in hints:
        values = window[:, COLUMN[name]]
        if np.isfinite(values).any() and test(values):
            _finding(out, 'error', 'units_' + name, message)
    # Humidity: above saturation at the day's maximum temperature is not physical
    # for a daily mean; frequent exceedance points to a conversion error upstream.
    shm, prs = window[:, COLUMN['SHM']], window[:, COLUMN['PRS']]
    ok = np.isfinite(shm) & np.isfinite(tx) & np.isfinite(prs) & (prs > 0)
    if ok.any():
        over = days[ok][shm[ok] > 1.05 * saturation_specific_humidity(tx[ok], prs[ok])]
        if over.size > max(3, 0.02 * ok.sum()):
            _finding(out, 'warning', 'humidity_above_saturation',
                     'SHM exceeds saturation at TMX on %d of %d days (%s): check how specific humidity was '
                     'derived (vapour pressure or RH units, mixing ratio, pressure)' % (over.size, ok.sum(), _days(over)))
    swapped = days[np.isfinite(tx) & np.isfinite(tn) & (tx < tn - 0.01)]
    if swapped.size:
        _finding(out, 'error', 'tmax_below_tmin', 'TMX < TMN on model days %s' % _days(swapped))
    outside = days[np.isfinite(t) & np.isfinite(tx) & np.isfinite(tn) & ((t < tn - 1.0) | (t > tx + 1.0))]
    if outside.size > 0.05 * days.size:
        _finding(out, 'warning', 'tmean_outside_range',
                 'TMP outside TMN..TMX by more than 1 K on %d days (%s)' % (outside.size, _days(outside)))
    for name in ('TMP', 'RSD'):
        values = window[:, COLUMN[name]]
        if days.size >= 30 and np.isfinite(values).all() and np.nanstd(values) == 0:
            _finding(out, 'warning', 'constant_' + name, '%s is constant over the run: fill values?' % name)
    # Radiation against the top of the atmosphere at this latitude and day.
    rsd = window[:, COLUMN['RSD']] * 86400 / 1e6
    ra = extraterrestrial_radiation(latitude, days)
    above = days[np.isfinite(rsd) & (rsd > 1.05 * ra + 0.5)]
    if above.size:
        _finding(out, 'error', 'radiation_above_top_of_atmosphere',
                 'shortwave above the top-of-atmosphere value for latitude %.2f on %d days (%s): '
                 'wrong latitude, units or day order?' % (latitude, above.size, _days(above)))
    # Seasonal cycle: only meaningful away from the tropics and over most of a year.
    if abs(latitude) >= 20 and days.size >= 300 and np.isfinite(t).all():
        summer = np.cos(2 * np.pi * (days - 200) / 365.0) * (1 if latitude > 0 else -1)
        r = float(np.corrcoef(t, summer)[0, 1])
        if r < 0.3:
            _finding(out, 'warning', 'season_out_of_phase',
                     'temperature does not peak in the local summer (correlation %.2f): shifted or '
                     'reversed time axis, other hemisphere, or wrong year?' % r)
        if np.isfinite(rsd).all():
            r = float(np.corrcoef(rsd, ra)[0, 1])
            if r < 0.3:
                _finding(out, 'warning', 'radiation_out_of_phase',
                         'radiation does not follow the solar cycle at latitude %.2f (correlation %.2f)'
                         % (latitude, r))
    return out


def check_case(case):
    """Findings for a PointCase: forcing, site and management, crop parameters."""
    out = check_forcing(case.forcing, case.latitude, case.start_doy, case.end_doy)
    if not -90 <= case.latitude <= 90 or not -180 <= case.longitude <= 360:
        _finding(out, 'error', 'coordinates', 'latitude/longitude outside the globe')
    if not case.start_doy <= case.planting_doy <= case.end_doy:
        _finding(out, 'warning', 'planting_outside_run',
                 'planting day %d is outside the simulated days %d..%d: no crop will grow'
                 % (case.planting_doy, case.start_doy, case.end_doy))
    if 0 < case.thermal_requirement < 5000:
        _finding(out, 'warning', 'thermal_requirement_units',
                 'thermal requirement %.0f looks like degree days; MATCRO expects degree hours (x 24)'
                 % case.thermal_requirement)
    if case.nitrogen_kg_ha > 1000:
        _finding(out, 'warning', 'nitrogen_units', 'nitrogen %.0f kg N/ha is very high: units?'
                 % case.nitrogen_kg_ha)
    try:
        shift = case.params['PLTDIF']
    except (KeyError, TypeError, IndexError):
        shift = None
    if shift:
        _finding(out, 'warning', 'pltdif_nonzero',
                 'crop parameter PLTDIF = %g shifts planting inside MATCRO; if planting_doy is already '
                 'the actual planting day, set PLTDIF to 0' % shift)
    return out


def errors(findings):
    return [f for f in findings if f['severity'] == 'error']
