"""Single-point simulations with named inputs and a daily result table.

Calendar: MATCRO model days 1..365 (no 29 February). ``forcing`` row d-1 is
model day d. Values outside the simulated days may be NaN, except that the
hourly interpolation also reads the previous day's Tmax/Tmin and the next day's
Tmin, and MATCRO wraps day 1's previous day to day 365 of the same array.
"""
import csv
import hashlib
from collections import OrderedDict

import numpy as np

from . import schema
from .params import CropParameters


class PointCase(object):
    """One point, one year. Forcing is (365, 9) in model units (schema.FORCING_UNITS)."""

    def __init__(self, year, latitude, longitude, forcing, soil_class, planting_doy, harvest_doy,
                 thermal_requirement, nitrogen_kg_ha, params, co2_ppm, vsat=0.0,
                 wind_height_m=10.0, irrigation=0, crop='Soybeans', start_doy=1, end_doy=365,
                 label=None):
        self.year, self.latitude, self.longitude = int(year), float(latitude), float(longitude)
        self.forcing = np.array(forcing, dtype=np.float64)
        if self.forcing.shape != (schema.DAYS, len(schema.FORCING)):
            raise ValueError('forcing must be (365, 9) in order %s' % (schema.FORCING,))
        self.soil_class, self.planting_doy, self.harvest_doy = int(soil_class), int(planting_doy), int(harvest_doy)
        self.thermal_requirement, self.nitrogen_kg_ha, self.vsat = \
            float(thermal_requirement), float(nitrogen_kg_ha), float(vsat)
        self.params, self.co2_ppm = params, float(co2_ppm)
        self.wind_height_m, self.irrigation, self.crop = float(wind_height_m), int(irrigation), crop
        self.start_doy, self.end_doy, self.label = int(start_doy), int(end_doy), label

    def static(self):
        return np.array([self.soil_class, self.planting_doy, self.harvest_doy, self.thermal_requirement,
                         self.nitrogen_kg_ha, self.vsat], dtype=np.float64)

    def param_array(self):
        return self.params.as_array() if isinstance(self.params, CropParameters) else \
            np.asarray(self.params, dtype=np.float64)

    def validate(self, allow_unverified_crop=False):
        problems = []
        if not 1 <= self.soil_class <= 11:
            problems.append('soil_class must be 1..11')
        if self.thermal_requirement <= 0:
            problems.append('thermal_requirement must be > 0 (degree hours)')
        if self.nitrogen_kg_ha < 0:
            problems.append('nitrogen_kg_ha must be >= 0')
        if not 1 <= self.start_doy <= self.end_doy <= schema.DAYS:
            problems.append('need 1 <= start_doy <= end_doy <= 365')
        if self.crop not in schema.CROPS:
            problems.append('crop must be one of %s' % (schema.CROPS,))
        elif self.crop not in schema.VERIFIED_CROPS and not allow_unverified_crop:
            problems.append('crop %s has not been verified with this runner; pass '
                            'allow_unverified_crop=True to run it anyway' % self.crop)
        days = range(self.start_doy - 1, self.end_doy)
        missing = [d + 1 for d in days if not np.isfinite(self.forcing[d, :8]).all()]
        if missing:
            problems.append('missing forcing on model days %s' % missing[:10])
        if problems:
            raise ValueError('; '.join(problems))

    def fingerprint(self):
        digest = hashlib.sha256()
        for array in (self.forcing, self.static(), self.param_array(),
                      np.array([self.year, self.latitude, self.longitude, self.co2_ppm, self.wind_height_m,
                                self.irrigation, self.start_doy, self.end_doy], dtype=np.float64)):
            digest.update(np.nan_to_num(np.ascontiguousarray(array), nan=-99999.0).tobytes())
        digest.update(self.crop.encode())
        return digest.hexdigest()


# Diagnostic period fields reported per day (others duplicate the state trace).
PERIOD_DAILY = (['season_id', 'active_steps'] + schema.DIAG_TOTALS +
                [s + '_mean' for s in schema.DIAG_SHARES] +
                ['normalization_steps', 'wstrs_mean', 'wstrs_min', 'temperature_min', 'temperature_max'])


class PointResult(object):
    def __init__(self, case, raw, kernel):
        self.case, self.raw, self.build = case, raw, kernel.record
        self.columns = OrderedDict()
        days = np.arange(case.start_doy, case.end_doy + 1)
        self.columns['model_doy'] = days
        trace = raw['trace'][0, days - 1, :]
        for name, first, length in kernel.layout:
            if name in ('TAVE5DAY', 'TMAX5DAY'):
                continue
            if length == 1:
                self.columns[name] = trace[:, first]
            else:
                for k in range(length):
                    self.columns['%s_%d' % (name, k + 1)] = trace[:, first + k]
        if 'periods' in raw:
            index = dict((d, i) for i, d in enumerate(days))
            table = dict((name, np.full(days.size, np.nan)) for name in PERIOD_DAILY)
            position = dict((name, schema.PERIOD_COLUMNS.index(name)) for name in PERIOD_DAILY)
            seen = set()
            for row in raw['periods'][0]:
                day = int(row[schema.PERIOD_COLUMNS.index('end_doy')])
                if day in seen:
                    raise RuntimeError('More than one diagnostic window ends on model day %d' % day)
                seen.add(day)
                if day in index:
                    for name in PERIOD_DAILY:
                        table[name][index[day]] = row[position[name]]
            self.columns.update(table)
            daily = raw['daily_diagnostics'][0, days - 1, :]
            for k, name in enumerate(schema.DAILY_DIAG_COLUMNS):
                if name in ('gdd_daily', 'gdd_accumulated'):
                    self.columns[name] = daily[:, k]
        for k, name in enumerate(schema.FORCING):
            self.columns['forcing_' + name] = case.forcing[days - 1, k]

    @property
    def harvests(self):
        initial = self.build['contract']['initial_outputs']
        out = []
        for slot, values in enumerate(self.raw['outputs'][0]):
            if values[0] != initial[0]:
                out.append(OrderedDict(zip(['slot'] + [n.lower() for n in schema.OUTPUTS],
                                           [slot + 1] + [float(v) for v in values])))
        return out

    @property
    def events(self):
        rows = []
        for row in self.raw.get('events', [np.empty((0, len(schema.EVENT_COLUMNS)))])[0]:
            item = OrderedDict(zip(schema.EVENT_COLUMNS, (float(v) for v in row)))
            item['event'] = schema.EVENT_TYPES.get(int(item['event_type']), 'unknown')
            rows.append(item)
        return rows

    def summary(self):
        events = self.events
        first = lambda kind: next((e['doy'] for e in events if e['event'] == kind), None)
        lai = self.columns['LAI']
        return OrderedDict([
            ('label', self.case.label), ('year', self.case.year),
            ('harvests', self.harvests), ('planting_doy', first('planting')),
            ('emergence_doy', first('emergence')), ('flowering_doy', first('flowering')),
            ('harvest_doy', first('harvest')),
            ('max_day_end_lai', float(np.nanmax(lai)) if np.isfinite(lai).any() else None),
            ('final_dvs', float(self.columns['DVS'][-1])),
            ('matcro_commit', self.build['matcro']['git_commit']),
            ('matcro_reviewed', self.build['matcro']['reviewed']),
            ('compiler', self.build['compiler']['version']),
            ('runner_version', self.build['runner_version']),
            ('input_sha256', self.case.fingerprint())])

    def rows(self):
        names = list(self.columns)
        for i in range(len(self.columns['model_doy'])):
            yield OrderedDict((n, self.columns[n][i]) for n in names)

    def write_csv(self, path):
        names = list(self.columns)
        with open(str(path), 'w', newline='', encoding='utf-8') as handle:
            writer = csv.writer(handle)
            writer.writerow(names)
            for i in range(len(self.columns['model_doy'])):
                writer.writerow(['' if (isinstance(v, float) and np.isnan(v)) else repr(float(v))
                                 if not isinstance(v, (int, np.integer)) else int(v)
                                 for v in (self.columns[n][i] for n in names)])

    def to_pandas(self):
        import pandas
        return pandas.DataFrame(self.columns)


def run_point(kernel, case, diagnostics=True, allow_unverified_crop=False):
    """Run one PointCase from MATCRO's initial state; returns a PointResult."""
    case.validate(allow_unverified_crop)
    raw = kernel.run(year=case.year, params=case.param_array(), latitude=[case.latitude],
                     longitude=[case.longitude], static=case.static()[None, :],
                     forcing=case.forcing[None, :, :], co2_ppm=case.co2_ppm,
                     wind_height_m=case.wind_height_m, start_doy=case.start_doy, end_doy=case.end_doy,
                     irrigation=case.irrigation, crop=case.crop, trace=True, diagnostics=diagnostics)
    return PointResult(case, raw, kernel)
