"""Crop parameter files (the 57-line ``CRP_FILE`` read by MATCRO's RDPRM).

MATCRO reads each line positionally as ``(A10,F20.0)``: the 10-character label
is ignored and line i fills the i-th RDPRM argument. Labels in the file may
differ from Fortran variable names (e.g. file ``LEVX1`` is Fortran ``LEFX1``),
so values can be addressed by either. Fortran names come from your MATCRO
source via the build record (``Kernel.parameter_names``).
"""
from pathlib import Path

import numpy as np


class ParameterError(ValueError):
    pass


class CropParameters(object):
    def __init__(self, values, labels, names=None, source=None):
        self.values = np.array(values, dtype=np.float64)
        self.labels = list(labels)
        self.names = list(names) if names is not None else None
        self.source = source
        if len(self.labels) != self.values.size:
            raise ParameterError('labels and values differ in length')
        if self.names is not None and len(self.names) != self.values.size:
            raise ParameterError('Parameter file has %d lines; this MATCRO source reads %d'
                                 % (self.values.size, len(self.names)))

    @classmethod
    def read(cls, path, names=None):
        lines = [line.rstrip('\r\n') for line in Path(path).read_text(encoding='utf-8-sig').splitlines()]
        count = len(names) if names is not None else len([l for l in lines if l.strip()])
        if len(lines) < count:
            raise ParameterError('%s has %d lines, expected %d' % (path, len(lines), count))
        labels, values = [], []
        for number, line in enumerate(lines[:count], 1):
            field = line[10:30].strip().replace('D', 'E').replace('d', 'e')
            try:
                values.append(float(field))
            except ValueError:
                raise ParameterError('%s line %d: cannot read a number from columns 11-30: %r'
                                     % (path, number, line))
            labels.append(line[:10].strip())
        return cls(values, labels, names, str(path))

    def _index(self, key):
        if self.names is not None and key in self.names:
            return self.names.index(key)
        if key in self.labels:
            return self.labels.index(key)
        lowered = [n.lower() for n in (self.names or [])]
        if key.lower() in lowered:
            return lowered.index(key.lower())
        raise KeyError('Unknown parameter %r' % key)

    def __getitem__(self, key):
        return float(self.values[self._index(key)])

    def __setitem__(self, key, value):
        self.values[self._index(key)] = float(value)

    def keys(self):
        return list(self.names or self.labels)

    def copy(self, **changes):
        other = CropParameters(self.values.copy(), self.labels, self.names, self.source)
        for key, value in changes.items():
            other[key] = value
        return other

    def as_array(self):
        return self.values.copy()

    def write(self, path):
        """Write in the (A10,F20.0) layout. 14 significant digits fit the field."""
        rows = []
        for label, value in zip(self.labels, self.values):
            if (self.names and self.names[self.labels.index(label)].upper() == 'VN') or label.upper() == 'VN':
                text = '%d' % int(value)
            else:
                text = ('%.13E' % value).replace('E', 'D')
            if len(label) > 10 or len(text) > 20:
                raise ParameterError('Cannot fit %s=%s into (A10,F20.0)' % (label, text))
            rows.append('%-10s%20s' % (label, text))
        with open(str(path), 'w', encoding='utf-8', newline='\n') as handle:
            handle.write('\n'.join(rows) + '\n')
