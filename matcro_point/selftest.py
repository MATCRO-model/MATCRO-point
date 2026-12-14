"""Software self-test on a synthetic point (no observations, no private data).

Checks that need only a built kernel and a crop parameter file:
1. a full season runs, harvests once and gives finite state;
2. stopping at day e reproduces the full run's day-e state exactly;
3. resuming from a saved state reproduces the uninterrupted run exactly;
4. recording diagnostics or hourly steps does not change any state or output,
   and the last hourly step of each day equals the day-end state;
5. weather after the stopping day is not read (NaN there changes nothing),
   apart from the documented next-day Tmin interpolation boundary;
6. for MATCRO revisions with run-time process switches: passing the defaults
   explicitly changes nothing, and flipping every switch changes the run.
These are consistency checks of MATCRO-point, not a validation of MATCRO.
"""
from collections import OrderedDict

import numpy as np

from . import schema
from .params import CropParameters
from .point import PointCase, run_point


def synthetic_forcing():
    """Smooth seasonal weather in model units, roughly a temperate summer."""
    day = np.arange(1, schema.DAYS + 1)
    season = np.sin(2 * np.pi * (day - 105) / 365.0)
    tmean = 288.15 + 10.0 * season
    forcing = np.column_stack([
        tmean, tmean + 5.0, tmean - 5.0,
        np.where(day % 4 == 0, 12.0, 0.5) / 86400.0,          # precipitation, kg m-2 s-1
        (15.0 + 8.0 * season) * 1e6 / 86400.0,               # shortwave, W m-2
        0.006 + 0.006 * (season + 1) / 2,                    # specific humidity
        np.full(day.size, 2.5), np.full(day.size, 101000.0), np.zeros(day.size)])
    return forcing


def synthetic_case(params):
    return PointCase(year=2001, latitude=36.0, longitude=138.0, forcing=synthetic_forcing(), soil_class=3,
                     planting_doy=140, harvest_doy=300, thermal_requirement=36000.0,
                     nitrogen_kg_ha=30.0, params=params, co2_ppm=400.0, wind_height_m=10.0,
                     start_doy=1, end_doy=365, label='synthetic')


def run(kernel, params_path):
    params = CropParameters.read(params_path, kernel.parameter_names)
    case = synthetic_case(params)
    checks = OrderedDict()
    full = run_point(kernel, case)
    raw = full.raw
    checks['season_harvested_once'] = len(full.harvests) == 1
    checks['state_finite'] = bool(np.isfinite(raw['trace'][0]).all())
    common = dict(year=case.year, params=case.param_array(), latitude=[case.latitude],
                  longitude=[case.longitude], static=case.static()[None, :], co2_ppm=case.co2_ppm,
                  wind_height_m=case.wind_height_m)
    forcing = case.forcing[None, :, :]
    exact = True
    for end in (150, 200, 250):
        part = kernel.run(forcing=forcing, end_doy=end, trace=False, **common)
        exact &= np.array_equal(part['state'][0], raw['trace'][0, end - 1])
    checks['stop_at_day_reproduces_full_run'] = bool(exact)
    first = kernel.run(forcing=forcing, end_doy=200, trace=False, **common)
    rest = kernel.run(forcing=forcing, start_doy=201, end_doy=365, state=first['state'],
                      outputs=first['outputs'], trace=False, **common)
    checks['resume_reproduces_full_run'] = bool(np.array_equal(rest['state'], raw['state']) and
                                                np.array_equal(rest['outputs'], raw['outputs']))
    plain = kernel.run(forcing=forcing, trace=True, diagnostics=False, **common)
    checks['diagnostics_do_not_change_results'] = bool(
        np.array_equal(plain['state'], raw['state']) and np.array_equal(plain['outputs'], raw['outputs'])
        and np.array_equal(plain['trace'], raw['trace']))
    steps = kernel.run(forcing=forcing, trace=True, hourly=True, **common)
    checks['hourly_record_does_not_change_results'] = bool(
        np.array_equal(steps['state'], raw['state']) and np.array_equal(steps['trace'], raw['trace']))
    last = steps['hourly'][0, :, -1, :kernel.nstate]
    checks['last_hourly_step_equals_day_end_state'] = bool(np.array_equal(last, raw['trace'][0]))
    end = 220
    blind = forcing.copy()
    blind[:, end:, :] = np.nan
    blind[:, end, 2] = forcing[:, end, 2]        # next-day Tmin used for hourly interpolation
    blind[:, 364, 1:3] = forcing[:, 364, 1:3]    # MATCRO wraps day 1's previous day to day 365
    cut = kernel.run(forcing=blind, end_doy=end, trace=False, **common)
    checks['future_weather_not_read'] = bool(np.array_equal(cut['state'][0], raw['trace'][0, end - 1]))
    if kernel.process_switches:
        # Plumbing only: the defaults passed explicitly change nothing, and the
        # opposite of every switch reaches the model (results differ).
        defaults = kernel.process_settings()
        same = kernel.run(forcing=forcing, trace=True, processes=defaults, **common)
        checks['explicit_default_processes_reproduce_run'] = bool(
            np.array_equal(same['trace'], raw['trace']) and np.array_equal(same['outputs'], raw['outputs']))
        flipped = dict((s['environment'], not s['default']) for s in kernel.process_switches)
        other = kernel.run(forcing=forcing, trace=True, processes=flipped, **common)
        checks['process_switches_reach_model'] = bool(not np.array_equal(other['trace'], raw['trace']))
    summary = full.summary()
    return OrderedDict([('passed', all(checks.values())), ('checks', checks),
                        ('synthetic_yield', summary['harvests'][0]['yld'] if summary['harvests'] else None),
                        ('matcro_reviewed', summary['matcro_reviewed']), ('compiler', summary['compiler'])])
