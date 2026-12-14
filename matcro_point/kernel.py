"""Low-level ctypes access to a built kernel library.

Most users want ``matcro_point.point.run_point``. This layer passes NumPy
arrays straight to the generated Fortran entry ``matcro_range`` and returns
raw arrays; it adds no unit conversion or calendar logic.

The Fortran recorder and trace buffers are module globals, so calls into one
library are serialized with a lock. Use separate processes for parallel runs.
"""
import ctypes
import json
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path

import numpy as np

from . import schema
from .build import RECORD, sha256_file

_LOCKS = {}
MEMORY_LIMIT_BYTES = 2 * 1024 ** 3


class KernelError(RuntimeError):
    pass


def _f64(array, shape, name):
    array = np.array(array, dtype=np.float64, order='F', copy=True)
    if array.shape != shape:
        raise KernelError('%s must have shape %s, got %s' % (name, shape, array.shape))
    return array


class Kernel(object):
    def __init__(self, build_dir):
        self.directory = Path(build_dir).resolve()
        record_path = self.directory / RECORD
        if not record_path.is_file():
            raise KernelError('No %s in %s; run `matcro-point build` first' % (RECORD, self.directory))
        self.record = json.loads(record_path.read_text(encoding='utf-8'))
        library = self.directory / self.record['library']
        if sha256_file(library) != self.record['library_sha256']:
            raise KernelError('Library checksum differs from its build record: %s' % library)
        contract = self.record['contract']
        if 'process_switches' not in contract:
            raise KernelError('This build was made by an older MATCRO-point version; rebuild it')
        self.process_switches = list(contract['process_switches'])
        self.parameter_names = list(contract['parameter_names'])
        self.layout = [tuple(item) for item in contract['state_layout']]
        self.nstate = sum(item[2] for item in self.layout)
        self.initial_outputs = list(contract['initial_outputs'])
        self._dll_dirs = []
        if os.name == 'nt':
            self._dll_dirs = [os.add_dll_directory(d) for d in self.record.get('runtime_dirs', [])
                              if Path(d).is_dir()]
        self.lib = ctypes.CDLL(str(library))
        self._lock = _LOCKS.setdefault(str(library).lower(), threading.RLock())
        f64 = np.ctypeslib.ndpointer(dtype=np.float64, flags='F_CONTIGUOUS')
        i32 = np.ctypeslib.ndpointer(dtype=np.int32, flags='F_CONTIGUOUS')
        c_int, c_double = ctypes.c_int, ctypes.c_double
        self.lib.matcro_range.argtypes = ([c_int] * 10 + [c_double] * 2 + [i32] + [f64] * 5 +
                                          [i32, f64, f64, i32])
        self.lib.mp_layout.argtypes = [ctypes.POINTER(c_int)] * 8
        self.lib.mp_hourly_begin.argtypes = [c_int, f64]
        self.lib.mp_hourly_end.argtypes = []
        self.lib.mp_trace_begin.argtypes = [c_int, f64]
        self.lib.mp_trace_end.argtypes = []
        self.lib.driver_diag_begin.argtypes = [c_int] * 3 + [f64, f64, i32, i32, f64]
        self.lib.driver_diag_daily_begin.argtypes = [c_int, f64]
        self.lib.driver_diag_end.argtypes = []
        for name in ('matcro_range', 'mp_layout', 'mp_trace_begin', 'mp_trace_end',
                     'mp_hourly_begin', 'mp_hourly_end',
                     'driver_diag_begin', 'driver_diag_daily_begin', 'driver_diag_end'):
            getattr(self.lib, name).restype = None
        sizes = [c_int() for _ in range(8)]
        self.lib.mp_layout(*[ctypes.byref(s) for s in sizes])
        native = [s.value for s in sizes]
        expected = [len(self.parameter_names), self.nstate, len(schema.FORCING), len(schema.STATIC),
                    len(schema.OUTPUTS), schema.DAYS, self.nstate + len(contract['hourly_extra']),
                    len(self.process_switches)]
        if native != expected:
            raise KernelError('Library layout %s differs from its build record %s' % (native, expected))

    @property
    def nparam(self):
        return len(self.parameter_names)

    def process_settings(self, processes=None):
        """{environment variable: value} for every process switch of this build.

        ``processes`` maps MATCRO's environment variable names (``MATCRO_`` may be
        left out, any case) to one of the values MATCRO accepts, or to True/False.
        Switches not given keep MATCRO's default (the variable unset). Values are
        reported with the first name MATCRO accepts for that setting."""
        known = dict((s['environment'].upper(), s) for s in self.process_switches)
        chosen = {}
        for key, value in (processes or {}).items():
            name = key.upper() if key.upper().startswith('MATCRO_') else 'MATCRO_' + key.upper()
            if name not in known:
                raise KernelError('Unknown process switch %r; this build has %s' % (
                    key, ', '.join(sorted(known)) or 'none (the MATCRO revision has no switches)'))
            switch = known[name]
            if isinstance(value, (bool, np.bool_)):
                chosen[name] = bool(value)
            elif str(value).strip().lower() in switch['values']:
                chosen[name] = switch['values'][str(value).strip().lower()]
            else:
                raise KernelError('%s must be one of %s (or True/False), got %r'
                                  % (name, ', '.join(switch['values']), value))
        settings = OrderedDict()
        for switch in self.process_switches:
            on = chosen.get(switch['environment'].upper(), switch['default'])
            settings[switch['environment']] = next(label for label, v in switch['values'].items() if v == on)
        return settings

    def _switch_array(self, processes):
        settings = self.process_settings(processes)
        values = [int(s['values'][settings[s['environment']]]) for s in self.process_switches]
        return np.array(values or [0], dtype=np.int32, order='F')

    def new_outputs(self, npoints, nyld):
        outputs = np.empty((npoints, nyld, len(schema.OUTPUTS)), order='F')
        outputs[:] = np.asarray(self.initial_outputs)
        return outputs

    def run(self, year, params, latitude, longitude, static, forcing, co2_ppm, wind_height_m,
            start_doy=1, end_doy=365, state=None, outputs=None, styr=None, enyr=None,
            irrigation=0, crop='Soybeans', active=None, trace=True, diagnostics=False,
            diagnostic_interval=1, season_carry=None, hourly=False, processes=None,
            memory_limit_bytes=MEMORY_LIMIT_BYTES):
        """Run model days start_doy..end_doy of one year for n points.

        ``state=None`` starts from MATCRO's initial state; pass the returned
        ``state``/``outputs``/``season_carry`` to continue the same points.
        ``processes`` selects MATCRO's run-time process switches (see
        ``process_settings``); a continued run must use the same settings.

        ``trace`` (default on) keeps the day-end state of every day, about
        0.46 MB per point; ``hourly`` keeps the state and step inputs/fluxes of
        every hourly step, about 12 MB per point. Both only copy values and do
        not change results. A call needing more than ``memory_limit_bytes`` for
        these records is refused: split the points into chunks, turn the
        records off, or raise the limit deliberately.
        """
        latitude = np.atleast_1d(np.asarray(latitude, dtype=np.float64))
        n = latitude.size
        longitude = _f64(np.atleast_1d(longitude), (n,), 'longitude')
        latitude = _f64(latitude, (n,), 'latitude')
        params = _f64(params, (self.nparam,), 'params')
        static = _f64(np.reshape(static, (n, -1)), (n, len(schema.STATIC)), 'static')
        forcing = _f64(np.reshape(forcing, (n, schema.DAYS, -1)), (n, schema.DAYS, len(schema.FORCING)),
                       'forcing')
        if crop not in schema.CROPS:
            raise KernelError('crop must be one of %s' % (schema.CROPS,))
        switches = self._switch_array(processes)
        styr = year if styr is None else int(styr)
        enyr = year if enyr is None else int(enyr)
        nyld = enyr - styr + 3
        initialize = 1 if state is None else 0
        state = np.zeros((n, self.nstate), order='F') if state is None else \
            _f64(state, (n, self.nstate), 'state')
        outputs = self.new_outputs(n, nyld) if outputs is None else \
            _f64(outputs, (n, nyld, len(schema.OUTPUTS)), 'outputs')
        active = np.ones(n, np.int32, order='F') if active is None else \
            np.array(active, dtype=np.int32, order='F')
        status = np.zeros(n, np.int32, order='F')
        nhourly = self.nstate + len(self.record['contract']['hourly_extra'])
        needed = 8 * n * schema.DAYS * ((self.nstate if trace else 0) +
                                        (schema.STEPS_PER_DAY * nhourly if hourly else 0))
        if needed > memory_limit_bytes:
            raise KernelError('Recording %s for %d points needs %.1f GB (limit %.1f GB). Run the points in '
                              'chunks, pass trace=False/hourly=False, or raise memory_limit_bytes.'
                              % ('+'.join(k for k, on in (('trace', trace), ('hourly', hourly)) if on), n,
                                 needed / 1e9, memory_limit_bytes / 1e9))
        result = {}
        with self._lock:
            if trace:
                buffer = np.full((n, schema.DAYS, self.nstate), np.nan, order='F')
                self.lib.mp_trace_begin(n, buffer)
                result['trace'] = buffer
            if hourly:
                steps = np.full((n, schema.DAYS, schema.STEPS_PER_DAY, nhourly), np.nan, order='F')
                self.lib.mp_hourly_begin(n, steps)
                result['hourly'] = steps
            if diagnostics:
                spacing = int(diagnostic_interval)
                if not 1 <= spacing <= schema.DAYS:
                    raise KernelError('diagnostic_interval must be 1..365 days')
                capacity = min(schema.MAX_PERIODS, (schema.DAYS + spacing - 1) // spacing +
                               schema.MAX_EVENTS + 2)
                periods = np.full((n, capacity, len(schema.PERIOD_COLUMNS)), np.nan, order='F')
                events = np.full((n, schema.MAX_EVENTS, len(schema.EVENT_COLUMNS)), np.nan, order='F')
                pc = np.zeros(n, np.int32, order='F')
                ec = np.zeros(n, np.int32, order='F')
                carry = np.zeros((n, schema.SEASON_CARRY), order='F') if season_carry is None else \
                    _f64(season_carry, (n, schema.SEASON_CARRY), 'season_carry')
                daily = np.zeros((n, schema.DAYS, len(schema.DAILY_DIAG_COLUMNS)), order='F')
                self.lib.driver_diag_begin(n, spacing, capacity, periods, events, pc, ec, carry)
                self.lib.driver_diag_daily_begin(n, daily)
            stamp = time.perf_counter()
            try:
                self.lib.matcro_range(n, nyld, int(year), styr, enyr, initialize, int(irrigation),
                                      schema.CROPS.index(crop) + 1, int(start_doy), int(end_doy),
                                      float(co2_ppm), float(wind_height_m), switches, params, latitude,
                                      longitude, static, forcing, active, state, outputs, status)
            finally:
                if trace:
                    self.lib.mp_trace_end()
                if hourly:
                    self.lib.mp_hourly_end()
                if diagnostics:
                    self.lib.driver_diag_end()
            result['seconds'] = time.perf_counter() - stamp
        bad = [(i, int(s)) for i, s in enumerate(status) if active[i] and s != 1]
        if bad:
            i, s = bad[0]
            raise KernelError('Point %d not run: %s (%d of %d points failed)'
                              % (i, schema.STATUS.get(s, 'status %d' % s), len(bad), n))
        result.update(state=state, outputs=outputs, status=status,
                      processes=self.process_settings(processes))
        if diagnostics:
            if (pc < 0).any() or (ec < 0).any():
                raise KernelError('Diagnostic buffer capacity exceeded; use a longer interval')
            result['periods'] = [periods[i, :pc[i], :].copy() for i in range(n)]
            result['events'] = [events[i, :ec[i], :].copy() for i in range(n)]
            result['daily_diagnostics'] = daily
            result['season_carry'] = carry
        return result
