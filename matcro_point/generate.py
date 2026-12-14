"""Generate the native single-point entry from your own MATCRO source.

The point/day/hour loop and all scientific module calls are *extracted* from
your ``MATCRO.f90``; this module only holds the extraction rules. The
generated Fortran is written into the build directory, never into this
repository, because it contains MATCRO code.

Every rule is anchored on statements of the reviewed MATCRO revisions. When the
source changes so that an anchor no longer matches, generation stops with
``SourceChanged`` naming the statement: review the upstream change, then update
these rules (see docs/upgrading.md). Matching anchors are a guard, not a proof
of scientific equivalence; the regression tests are the second guard.

MATCRO's run-time process switches (environment variables read with
GET_ENVIRONMENT_VARIABLE and mapped by SELECT CASE) are read from the source and
become arguments of the generated entry; MATCRO's own optional point output
files and paired comparisons are switched off.
"""
import hashlib
import json
import re

from . import __version__, schema, source

GENERATOR_VERSION = 3

_NUMBER = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[DdEe][-+]?\d+)?'


class SourceChanged(ValueError):
    """MATCRO source no longer matches the reviewed extraction rules."""


def _squash(text):
    return re.sub(r'\s+', '', text).upper()


def _one(text, needle, what):
    count = text.count(needle)
    if count != 1:
        raise SourceChanged('%s: expected exactly one %r, found %d'
                            % (what, needle.strip()[:90], count))
    return text.index(needle)


def _between(text, start, end, what):
    i = _one(text, start, what)
    j = text.find(end, i + len(start))
    if j < 0:
        raise SourceChanged('%s: end marker %r not found' % (what, end.strip()[:90]))
    return text[i:j]


def _require(text, statement, what):
    if _squash(statement) not in _squash(text):
        raise SourceChanged('%s: statement not found: %s' % (what, statement))


def _replace_once(text, old, new, what):
    _one(text, old, what)
    return text.replace(old, new, 1)


def _fortran_double(value):
    return ('%.17e' % value).replace('e', 'd')


def _number(text):
    return float(text.replace('D', 'E').replace('d', 'e'))


def _statement_end(text, start):
    """Index of the end of the statement that starts at ``start``, following
    '&' continuation lines (comment and blank lines in between are skipped)."""
    pos, continuing = start, True
    while True:
        end = text.find('\n', pos)
        end = len(text) if end < 0 else end
        code = source.code_lines(text[pos:end]).rstrip()
        if code:
            continuing = code.endswith('&')
        if not continuing or end >= len(text):
            return end
        pos = end + 1


def _call(text, name, what):
    """(line start, statement end) of the single ``CALL name(...)`` statement."""
    found = list(re.finditer(r'^[ \t]*CALL[ \t]+%s[ \t]*\(' % name, text, re.M | re.I))
    if len(found) != 1:
        raise SourceChanged('%s: expected exactly one CALL %s(...) statement, found %d'
                            % (what, name, len(found)))
    return found[0].start(), _statement_end(text, found[0].start())


def _insert_after_call(text, name, lines, what):
    end = _call(text, name, what)[1]
    return text[:end] + '\n' + lines + text[end:]


# ---------------------------------------------------------------------------
# Facts read from MATCRO.f90 (checked, then used by the generator and Python)
# ---------------------------------------------------------------------------

def parameter_names(main):
    """Crop-parameter variable names in file order, from the RDPRM call."""
    calls = re.findall(r'CALL\s+RDPRM\s*\(\s*CRP_FILE\s*,(.*?)\)', main, re.S | re.I)
    if len(calls) != 1:
        raise SourceChanged('crop parameters: expected one CALL RDPRM(CRP_FILE,...), found %d'
                            % len(calls))
    names = [n.strip() for n in calls[0].replace('&', ' ').split(',')]
    if not names or not all(re.match(r'^[A-Za-z]\w*$', n) for n in names):
        raise SourceChanged('crop parameters: cannot parse RDPRM argument list')
    return names


def initial_state(main):
    """Initial values of carried state, from the 'Initialize state variables' block."""
    block = _between(main, '!! Initialize state variables !!', '!! Initialize soil water',
                     'state initialization')
    values = {}
    for name, value in re.findall(r'\bp(\w+)\((?::,)*:\)\s*=\s*(' + _NUMBER + ')', block):
        values[name] = _number(value)
    expected = [n for n in schema.STATE_SCALARS if n != 'YLDn'] + ['TAVE5DAY', 'TMAX5DAY']
    missing = [n for n in expected if n not in values]
    extra = sorted(set(values) - set(expected))
    if missing or extra:
        raise SourceChanged('state initialization changed: missing %s, unexpected %s'
                            % (missing, extra))
    soil = _between(main, '!! Initialize soil water', '!! [Initialization for Yield',
                    'soil water initialization')
    for statement in ('pWSL(ILON,ILAT,:)=FCS(SOILTXT(ILON,ILAT))',
                      'IF(PLTDOY(ILON,ILAT)<HVTDOY(ILON,ILAT))THEN YLDn(ILON,ILAT)=1 ELSE YLDn(ILON,ILAT)=2'):
        _require(soil, statement, 'soil water / harvest index initialization')
    return values


def initial_outputs(main):
    values = dict((name, _number(value)) for name, value in
                  re.findall(r'\b(YLD|LAImx|SIC|SIH)\(:,:,:\)\s*=\s*(' + _NUMBER + ')', main))
    missing = [n for n in schema.OUTPUTS if n not in values]
    if missing:
        raise SourceChanged('output initialization not found for %s' % missing)
    return [values[n] for n in schema.OUTPUTS]


def check_state_transfer(main):
    """The carried state in MATCRO.f90 must be exactly schema.STATE_* ."""
    expected = set(n for n in schema.STATE_SCALARS if n != 'YLDn') | \
        set(n for n, _ in schema.STATE_ARRAYS)
    store = _between(main, '!! Store state variables', 'END IF', 'state store block')
    pairs = re.findall(r'\bp(\w+)\(ILON,ILAT(?:,:)?\)\s*=\s*(\w+)', store)
    restore = _between(main, '!! Update state variables', 'IF(YEAR==STYR', 'state restore block')
    back = re.findall(r'\b(\w+)(?:\(:\))?\s*=\s*p(\w+)\(ILON,ILAT', restore)
    for label, found in (('stored', pairs), ('restored', back)):
        names = set(a for a, b in found)
        if any(a != b for a, b in found) or names != expected:
            raise SourceChanged('carried state changed (%s): added %s, removed %s'
                                % (label, sorted(names - expected), sorted(expected - names)))


CALLER_CONTRACT = (
    # Point eligibility; reproduced in the generated entry.
    'IF(GDHm(ILON,ILAT) > 0.D0 .AND. NFERT(ILON,ILAT) > -1.D0 .AND. '
    'SOILTXT(ILON,ILAT)<12 .AND. SOILTXT(ILON,ILAT) > 0)THEN',
    'IF(INPRS(ILON,ILAT,1) > -1.D0 .AND. INWND(ILON,ILAT,1)>-1.D0 .AND. INTMP(ILON,ILAT,1)>-1.D0 '
    '.AND. INTMX(ILON,ILAT,1)>-1.D0 .AND. INTMN(ILON,ILAT,1)>-1.D0 .AND. INPRC(ILON,ILAT,1)>-1.D0 '
    '.AND. INSHM(ILON,ILAT,1)>-1.D0 .AND. INRSD(ILON,ILAT,1)>-1.D0)THEN',
    # Day range per year; the caller passes start_doy/end_doy accordingly.
    'IF(YEAR==STYR .AND. YEAR==ENYR)THEN STDD=STDOY ENDD=ENDOY ELSE if(YEAR==STYR)THEN STDD=STDOY '
    'ENDD=NDAY ELSE if(YEAR==ENYR)THEN STDD=1 ENDD=ENDOY ELSE STDD=1 ENDD=NDAY END IF',
    # Cell-centre coordinates; reproduced by matcro_point.formats.
    'LON = WEST + WERES * ILON - (WERES/2.D0)',
    'LAT = SOUTH + NSRES * ILAT - (NSRES/2.D0)',
    'NYLD = ENYR - STYR + 3',
)


def check_caller_contract(main):
    for statement in CALLER_CONTRACT:
        _require(main, statement, 'driver contract')


# ---------------------------------------------------------------------------
# Run-time switches of the main program
# ---------------------------------------------------------------------------

_ENV_CALL = re.compile(r"CALL\s+GET_ENVIRONMENT_VARIABLE\s*\(\s*'(\w+)'\s*,\s*(\w+)", re.I)


def _setup_code(main):
    """Comment-free main program text before the daily loop."""
    code = source.code_lines(main)
    loop = re.search(r'^\s*DO\s+DOY\s*=\s*STDD\s*,\s*ENDD\s*$', code, re.M | re.I)
    return code[:loop.start()] if loop else code


def _environment_blocks(main):
    """[(variable name, holder, code up to the next GET_ENVIRONMENT_VARIABLE)]."""
    code = _setup_code(main)
    calls = list(_ENV_CALL.finditer(code))
    return [(m.group(1), m.group(2).lower(),
             code[m.end():calls[k + 1].start() if k + 1 < len(calls) else len(code)])
            for k, m in enumerate(calls)]


def output_options(main):
    """Logical variables that switch on MATCRO's own optional output files or
    paired comparisons: set from LEN_TRIM(<environment value>) > 0, or an .OR. of
    such variables. They are .FALSE. in MATCRO when the variable is unset, and
    always .FALSE. in MATCRO-point."""
    options = []
    for _, holder, chunk in _environment_blocks(main):
        options += [v.lower() for v in re.findall(
            r'^\s*(\w+)\s*=\s*LEN_TRIM\s*\(\s*%s\s*\)\s*>\s*0\s*$' % holder, chunk, re.M | re.I)]
    for target, expression in re.findall(r'^\s*(\w+)\s*=\s*(\w+(?:\s*\.OR\.\s*\w+)+)\s*$',
                                         _setup_code(main), re.M | re.I):
        if all(n.lower() in options for n in re.split(r'\s*\.OR\.\s*', expression, flags=re.I)):
            options.append(target.lower())
    return sorted(set(options))


def _truth(expression, options, what):
    # The message names no source text: reports of this check may be public.
    text = re.sub(r'\s+', '', expression).lower()
    negate = text.startswith('.not.')
    text = text[5:] if negate else text
    if text in ('.true.', '.false.'):
        value = text == '.true.'
    elif text in options:
        value = False
    else:
        raise SourceChanged('%s: a CASE assigns a value other than .TRUE., .FALSE. or '
                            '(.NOT.) an output option' % what)
    return value != negate


def process_switches(main):
    """MATCRO's run-time process switches, in source order.

    Each is an environment variable whose value selects, by SELECT CASE, the
    value of one logical variable. Returns a list of dicts: ``environment``,
    ``variable``, ``values`` ({accepted value: bool}) and ``default`` (the bool
    used when the environment variable is unset, with output options off).
    """
    options = output_options(main)
    switches = []
    for environment, holder, chunk in _environment_blocks(main):
        block = re.search(r'^\s*SELECT\s+CASE\s*\(\s*%s\s*\)\s*$(.*?)^\s*END\s*SELECT\s*$' % holder,
                          chunk, re.M | re.S | re.I)
        if not block:
            continue
        what = 'process switch %s' % environment
        variable, values, has_default = None, {}, False
        for clause in re.split(r'^\s*CASE\b', block.group(1), flags=re.M | re.I)[1:]:
            head, _, body = clause.partition('\n')
            if head.strip().upper().startswith('DEFAULT'):
                if not re.search(r'\bSTOP\b', body, re.I):
                    raise SourceChanged('%s: CASE DEFAULT does not stop the program' % what)
                has_default = True
                continue
            labels = re.findall(r"'([^']*)'", head)
            statements = [s.strip() for s in body.strip().splitlines() if s.strip()]
            assignment = re.match(r'^(\w+)\s*=\s*(.+)$', statements[0]) if len(statements) == 1 else None
            if not labels or not assignment:
                raise SourceChanged('%s: expected one logical assignment per CASE' % what)
            name = assignment.group(1).lower()
            if variable not in (None, name):
                raise SourceChanged('%s sets both %s and %s' % (what, variable, name))
            variable = name
            for label in labels:
                values[label] = _truth(assignment.group(2), options, what)
        if variable is None or '' not in values or not has_default:
            raise SourceChanged('%s: no default (unset) value or no CASE DEFAULT' % what)
        default = values.pop('')
        if not values or set(values.values()) != {True, False}:
            raise SourceChanged('%s: values do not select both settings' % what)
        switches.append({'environment': environment, 'variable': variable,
                         'values': values, 'default': default})
    names = [s['variable'] for s in switches]
    if len(set(names)) != len(names):
        raise SourceChanged('process switches: one variable is set by several environment variables')
    return switches


def _logical_variables(main):
    names = set()
    for declared in re.findall(r'^\s*LOGICAL\b[^:\n]*::(.*)$|^\s*LOGICAL\s+(\w.*)$',
                               source.code_lines(main), re.M | re.I):
        for item in (declared[0] or declared[1]).split(','):
            match = re.match(r'\s*(\w+)', item)
            if match:
                names.add(match.group(1).lower())
    return names


def loop_switches(main, loop):
    """(switches, output options) used by the extracted loop.

    Every logical variable the loop reads must be one of the two: it is set
    outside the loop in MATCRO, so MATCRO-point has to set it itself."""
    used = set(w.lower() for w in re.findall(r'\b([A-Za-z]\w*)\b', loop)) & _logical_variables(main)
    switches = [s for s in process_switches(main) if s['variable'] in used]
    options = [o for o in output_options(main) if o in used]
    unknown = sorted(used - set(s['variable'] for s in switches) - set(options))
    if unknown:
        raise SourceChanged('daily loop uses logical variables that are neither process switches nor '
                            'output options: %s' % unknown)
    return switches, options


# Variables the generated entry sets before the loop (besides crop parameters and state).
ENTRY_SET = ('TRES', 'clmTRES', 'NDAY', 'STDD', 'ENDD', 'LAT', 'LON', 'ILAT', 'ILON', 'YLDn',
             'NYLD', 'CRP_NAME', 'CO2PPM', 'WND_HGT', 'IRR', 'YEAR', 'STYR', 'ENYR')


def _statements(code):
    """Comment-free code joined into one line per statement."""
    return [s.strip() for s in re.sub(r'&[ \t]*\n[ \t]*&?', ' ', code).splitlines() if s.strip()]


def _split_if(statement):
    """(condition, rest) of 'IF (condition) rest', or (None, statement)."""
    match = re.match(r'(?:ELSE\s*)?IF\s*\(', statement, re.I)
    if not match:
        return None, statement
    depth = 0
    for i in range(match.end() - 1, len(statement)):
        depth += {'(': 1, ')': -1}.get(statement[i], 0)
        if depth == 0:
            return statement[match.end():i], statement[i + 1:].strip()
    return None, statement


def _words(text):
    return set(w.lower() for w in re.findall(r'\b([A-Za-z]\w*)\b', re.sub(r"'[^']*'", '', text)))


def check_loop_inputs(main, options):
    """Every extracted variable the loop reads must be set in the loop, by the
    generated entry, or by its declaration. Code that only runs when an output
    option is on (always off here) is ignored."""
    declared = {}
    for line in source.code_lines(_declarations(main)).splitlines():
        initialized = 'PARAMETER' in line.upper()
        body = line.split('::', 1)[1] if '::' in line else \
            re.sub(r'^\s*(REAL\s*\*\s*8|REAL\s*\(\s*8\s*\)|REAL|INTEGER)\s*', '', line, flags=re.I)
        while re.search(r'\([^()]*\)|\[[^\[\]]*\]', body):
            body = re.sub(r'\([^()]*\)|\[[^\[\]]*\]', '', body)
        for item in body.split(','):
            name = re.match(r'\s*(\w+)', item)
            if name:
                declared[name.group(1).lower()] = initialized or '=' in item
    off = set(options) | {'or', 'and', 'not'}
    dead_stack, read, written = [], set(), set()
    for statement in _statements(source.code_lines(_raw_loop(main))):
        dead = bool(dead_stack) and dead_stack[-1]
        upper = statement.upper()
        condition, rest = _split_if(statement)
        is_off = condition is not None and _words(condition) <= off
        if re.match(r'END\s*IF\b', upper):
            dead_stack.pop()
            continue
        if condition is not None and rest.upper() == 'THEN':
            if upper.startswith('ELSE'):
                dead_stack[-1] = (len(dead_stack) > 1 and dead_stack[-2]) or is_off
            else:
                dead_stack.append(dead or is_off)
            if not (dead or is_off):
                read |= _words(condition)
            continue
        if upper == 'ELSE':
            dead_stack[-1] = len(dead_stack) > 1 and dead_stack[-2]
            continue
        if dead or is_off:
            continue
        if condition is not None:
            read |= _words(condition)
        call = re.match(r'CALL\s+\w+\s*(\((.*)\))?\s*$', rest, re.I | re.S)
        if call:
            written |= _words(call.group(2) or '')     # arguments may be outputs
            continue
        target = re.match(r'(?:DO\s+)?(\w+)\s*(\([^=]*\))?\s*=(?!=)(.*)$', rest, re.I | re.S)
        if target:
            written.add(target.group(1).lower())
            read |= _words((target.group(2) or '') + ' ' + target.group(3))
        else:
            read |= _words(rest)
    provided = set(n.lower() for n in ENTRY_SET) | set(n.lower() for n in parameter_names(main)) | \
        set(n.lower() for n, _, _ in schema.state_layout())
    unset = sorted(n for n in read & set(declared) if not declared[n] and n not in written | provided)
    if unset:
        raise SourceChanged('daily loop reads variables that MATCRO sets only before the loop, which '
                            'the generated entry would leave unset: %s' % unset)


def _switch_material(switches, options):
    """Part of the extraction fingerprint (empty for sources without switches)."""
    material = {}
    if switches:
        material['process_switches'] = [[s['environment'], s['variable'], sorted(s['values'].items()),
                                         s['default']] for s in switches]
    if options:
        material['output_options'] = options
    return material


# ---------------------------------------------------------------------------
# Generation
# ---------------------------------------------------------------------------

def _state_assignments(target, indent='    '):
    """Fortran lines copying model variables into ``target(... ,i)``."""
    lines = []
    for name, first, length in schema.state_layout():
        if length == 1:
            lines.append('%s%s%d) = %s' % (indent, target, first + 1, name))
        else:
            lines.append('%s%s%d:%d)=%s' % (indent, target, first + 1, first + length, name))
    return '\n'.join(lines)


def _state_restore():
    lines = []
    for name, first, length in schema.state_layout():
        if length == 1:
            if name in schema.STATE_INTEGERS:
                lines.append('    %s = INT(state(p,%d))' % (name, first + 1))
            else:
                lines.append('    %s = state(p,%d)' % (name, first + 1))
        else:
            lines.append('    %s=state(p,%d:%d)' % (name, first + 1, first + length))
    return '\n'.join(lines)


def _state_initialize(values):
    lines = ['      state(p,:)=0d0']
    for name, first, length in schema.state_layout():
        if name in values:
            span = '%d' % (first + 1) if length == 1 else '%d:%d' % (first + 1, first + length)
            lines.append('      state(p,%s)=%s' % (span, _fortran_double(values[name])))
    yldn = schema.state_index('YLDn') + 1
    wsl = [(f, n) for name, f, n in schema.state_layout() if name == 'WSL'][0]
    lines += ['      state(p,%d)=1d0' % yldn,
              '      if(static(p,2)>=static(p,3)) state(p,%d)=2d0' % yldn,
              '      state(p,%d:%d)=FCS(INT(static(p,1)))' % (wsl[0] + 1, wsl[0] + wsl[1])]
    return '\n'.join(lines)


def _raw_loop(main):
    """The daily loop of MATCRO.f90 as extracted, without comment lines."""
    start = '                 DO DOY  = STDD,ENDD'
    end = '                 !! Store state variables'
    i = _one(main, start, 'daily loop')
    j = _one(main, end, 'daily loop end')
    return '\n'.join(line for line in main[i:j].splitlines() if not line.lstrip().startswith('!'))


def extraction_fingerprint(main):
    """SHA256 of everything the generator takes from MATCRO.f90.

    Two MATCRO.f90 files with the same fingerprint give the same generated entry:
    edits elsewhere in the main program (I/O, logging, OpenMP directives) do not
    change it. Comment-only lines, trailing spaces and blank lines are ignored.
    The run-time process switches (accepted values and defaults) and the output
    options switched off are part of it when the source has them.
    """
    check_state_transfer(main)
    check_caller_contract(main)
    tidy = lambda text: '\n'.join(l.rstrip() for l in text.splitlines() if l.strip())
    material = {'loop': tidy(_raw_loop(main)), 'declarations': tidy(_declarations(main)),
                'parameters': parameter_names(main), 'initial_state': initial_state(main),
                'initial_outputs': initial_outputs(main)}
    material.update(_switch_material(*loop_switches(main, _raw_loop(main))))
    return hashlib.sha256(json.dumps(material, sort_keys=True).encode('utf-8')).hexdigest()


def _loop(main):
    loop = _raw_loop(main)
    # Daily forcing only: keep the interpolation branch of IF(clmTRES<86400).
    loop, count = re.subn(r'IF\(clmTRES<86400\).*?ELSE[^\n]*\n(.*?)END IF', r'\1', loop, flags=re.S)
    if count != 1:
        raise SourceChanged('daily loop: expected one IF(clmTRES<86400) branch, found %d' % count)
    for index, name in enumerate(schema.FORCING_ARRAYS, 1):
        loop = re.sub(r'\b' + name + r'\(ILON,ILAT,([^()]*)\)', r'forcing(p,\1,%d)' % index, loop)
    for index, name in enumerate(schema.STATIC, 1):
        replacement = 'static(p,%d)' % index
        if name in schema.STATIC_INTEGERS:
            replacement = 'INT(%s)' % replacement
        loop = loop.replace('%s(ILON,ILAT)' % name, replacement)
    loop = loop.replace('YLDn(ILON,ILAT)', 'YLDn')
    for index, name in enumerate(schema.OUTPUTS, 1):
        loop = loop.replace('%s(ILON,ILAT,1:NYLD)' % name, 'outputs(p,1:NYLD,%d)' % index)
    leftover = re.findall(r'\w+\(ILON,ILAT[^)]*\)', loop)
    if leftover:
        raise SourceChanged('daily loop uses grid arrays without a mapping: %s'
                            % sorted(set(leftover)))
    ends = list(re.finditer(r'\n {17}END DO[ \t]*(?=\n|$)', loop))
    if len(ends) != 1:
        raise SourceChanged('daily loop: cannot find the single END DO of the DOY loop')
    # Read-only copy of the day-end state; inactive unless Python passes a buffer.
    trace = ('\n    if(associated(point_trace)) then\n' +
             _state_assignments('point_trace(p,DOY,', '      ') + '\n    end if')
    k = ends[0].start()
    loop = loop[:k] + trace + loop[k:]
    # Optional hourly record after the last scientific call of each step
    # (after the whole CALL SOIL statement, including continuation lines).
    extra = ['      point_hourly(p,DOY,IHOUR,%d) = %s' % (schema.STATE_SIZE + i, name)
             for i, name in enumerate(schema.HOURLY_EXTRA, 1)]
    hourly = ('    if(associated(point_hourly)) then\n' +
              _state_assignments('point_hourly(p,DOY,IHOUR,', '      ') + '\n' + '\n'.join(extra) +
              '\n    end if')
    return _insert_after_call(loop, 'SOIL', hourly, 'daily loop')


def _declarations(main):
    block = _between(main, '  ![ Leaf photosynthesis ]!', '  !! [Grids number', 'declarations')
    lines = [line for line in block.splitlines()
             if re.match(r'\s*(REAL|INTEGER)', line, re.I) and 'ALLOCATABLE' not in line.upper()]
    text = '\n'.join(lines)
    _require(text, 'FCS(1:13)', 'field capacity table declaration')
    # These become dummy arguments of the generated entry.
    text = re.sub(r'^\s*INTEGER\s+(YEAR|STYR|ENYR|IRR)\b.*$', '', text, flags=re.M | re.I)
    text = re.sub(r'^\s*REAL\*8\s+(CO2PPM|WND_HGT)\b.*$', '', text, flags=re.M | re.I)
    return '\n'.join(line for line in text.splitlines() if line.strip())


def _crop_select():
    lines = ['  select case(crop_code)']
    for code, name in enumerate(schema.CROPS, 1):
        lines.append("  case(%d)\n    CRP_NAME='%s'" % (code, name))
    lines.append('  case default\n    status=4\n    return\n  end select')
    return '\n'.join(lines)


def _switch_code(switches, options):
    """(declarations, assignments) of the logical variables the loop reads."""
    names = [s['variable'] for s in switches] + list(options)
    if not names:
        return '', ''
    declarations = '  logical :: ' + ', '.join(names)
    lines = ['  %s = switches(%d) /= 0' % (s['variable'], i) for i, s in enumerate(switches, 1)]
    lines += ['  %s = .false.' % name for name in options]
    return declarations, '\n'.join(lines)


ENTRY = '''! Generated by matcro_point {package_version} (generator {generator_version}).
! Contains code extracted from your MATCRO.f90. It is written only into your
! build directory: do not commit or redistribute it separately from MATCRO.
! MATCRO.f90 normalized SHA256: {main_sha256}
module matcro_point_native
use iso_c_binding
use mod_fnc, only: CALHOUR, SINB
use mod_tinterp, only: TINTERP
use mod_rad, only: RAD
use mod_phsyn, only: PHSYN
use mod_crop, only: CROP
use mod_soil, only: SOIL
implicit none
real(c_double), pointer :: point_trace(:,:,:)=>null()
real(c_double), pointer :: point_hourly(:,:,:,:)=>null()
contains
subroutine mp_layout(nparam,nstate,nforcing,nstatic,noutput,ndays,nhourly,nswitch) bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: mp_layout
  integer(c_int), intent(out) :: nparam,nstate,nforcing,nstatic,noutput,ndays,nhourly,nswitch
  nparam={nparam}
  nstate={nstate}
  nforcing={nforcing}
  nstatic={nstatic}
  noutput={noutput}
  ndays=365
  nhourly={nhourly}
  nswitch={nswitch}
end subroutine mp_layout
subroutine mp_trace_begin(n,buffer) bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: mp_trace_begin
  integer(c_int),value :: n
  real(c_double),target,intent(inout) :: buffer(n,365,{nstate})
  point_trace=>buffer
end subroutine mp_trace_begin
subroutine mp_trace_end() bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: mp_trace_end
  nullify(point_trace)
end subroutine mp_trace_end
subroutine mp_hourly_begin(n,buffer) bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: mp_hourly_begin
  integer(c_int),value :: n
  real(c_double),target,intent(inout) :: buffer(n,365,24,{nhourly})
  point_hourly=>buffer
end subroutine mp_hourly_begin
subroutine mp_hourly_end() bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: mp_hourly_end
  nullify(point_hourly)
end subroutine mp_hourly_end
subroutine matcro_range(npoints,nyld,year,styr,enyr,initialize,irr,crop_code,start_doy,end_doy, &
                        co2ppm,wnd_hgt,switches,parameters,latitude,longitude,static,forcing,active, &
                        state,outputs,status) bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: matcro_range
  integer(c_int), value :: npoints, nyld, year, styr, enyr, initialize, irr
  integer(c_int), value :: crop_code, start_doy, end_doy
  real(c_double), value :: co2ppm, wnd_hgt
  integer(c_int), intent(in) :: switches({nswitch_dim})
  real(c_double), intent(in) :: parameters({nparam}), latitude(npoints), longitude(npoints)
  real(c_double), intent(in) :: static(npoints,{nstatic}), forcing(npoints,365,{nforcing})
  integer(c_int), intent(in) :: active(npoints)
  real(c_double), intent(inout) :: state(npoints,{nstate}), outputs(npoints,nyld,{noutput})
  integer(c_int), intent(out) :: status(npoints)
  include 'param.inc'
  integer :: p, yldn, tres, clmTRES, nday
  character(200) :: crp_name
  real(8) :: TAVE5DAY(120), TMAX5DAY(5)
  real(8) :: YLDv(nyld), LAImxv(nyld), SICv(nyld), SIHv(nyld)
{declarations}
{switch_declarations}
  TRES=3600
  clmTRES=86400
  NDAY=365
  status=0
{crop_select}
  if(start_doy<1 .or. end_doy>365 .or. start_doy>end_doy) then
    status=4
    return
  end if
  STDD=start_doy
  ENDD=end_doy
{params}
{switch_assignments}
  do p=1,npoints
    if(active(p)==0) cycle
    ! Same eligibility as the MATCRO main program; checked before any table lookup.
    if(.not.(static(p,4)>0d0 .and. static(p,5)>-1d0 .and. &
             INT(static(p,1))<12 .and. INT(static(p,1))>0)) then
      status(p)=2
      cycle
    end if
    if(any(forcing(p,1,1:8)<=-1d0)) then
      status(p)=3
      cycle
    end if
    if(initialize==1 .or. state(p,{yldn_index})==0d0) then
{initialize}
    end if
    LAT=latitude(p)
    LON=longitude(p)
    ILAT=1
    ILON=p
{restore}
{loop}
{save}
    status(p)=1
  end do
end subroutine matcro_range
end module matcro_point_native
'''


def generate(main, crop):
    """Return (entry_source, instrumented_crop_source, contract) from normalized text."""
    names = parameter_names(main)
    init = initial_state(main)
    outputs = initial_outputs(main)
    check_state_transfer(main)
    check_caller_contract(main)
    switches, options = loop_switches(main, _raw_loop(main))
    check_loop_inputs(main, options)
    switch_declarations, switch_assignments = _switch_code(switches, options)
    params = '\n'.join('  %s = %s' % (name, ('INT(parameters(%d))' % i) if name.upper() == 'VN'
                                      else 'parameters(%d)' % i)
                       for i, name in enumerate(names, 1))
    entry = ENTRY.format(
        package_version=__version__, generator_version=GENERATOR_VERSION,
        main_sha256=hashlib.sha256(main.encode('utf-8')).hexdigest(),
        nparam=len(names), nstate=schema.STATE_SIZE, nforcing=len(schema.FORCING),
        nstatic=len(schema.STATIC), noutput=len(schema.OUTPUTS), nhourly=schema.HOURLY_SIZE,
        nswitch=len(switches), nswitch_dim=max(1, len(switches)),
        declarations=_declarations(main), switch_declarations=switch_declarations,
        crop_select=_crop_select(), params=params, switch_assignments=switch_assignments,
        yldn_index=schema.state_index('YLDn') + 1, initialize=_state_initialize(init),
        restore=_state_restore(), loop=_loop(main), save=_state_assignments('state(p,'))
    entry, crop = instrument(entry, crop)
    contract = {'parameter_names': names,
                'state_layout': [[n, f, k] for n, f, k in schema.state_layout()],
                'state_integers': list(schema.STATE_INTEGERS),
                'initial_state': init, 'initial_outputs': outputs,
                'forcing': list(schema.FORCING), 'static': list(schema.STATIC),
                'outputs': list(schema.OUTPUTS), 'crops': list(schema.CROPS),
                'hourly_extra': list(schema.HOURLY_EXTRA),
                'tres_seconds': schema.TRES_SECONDS,
                'process_switches': switches, 'output_options_off': options}
    return entry, crop, contract


# ---------------------------------------------------------------------------
# Read-only diagnostic hooks (recorder in fortran/diagnostics.f90)
# ---------------------------------------------------------------------------

_DIAG_STATE = ('[DVS,LAI,WLF+WST+WSO+WAR+WIR,WLF,WST,WSO,WRT,WAR,WIR,WDL,HGT,ROT,SLN,CDI,HDI,'
               'NHED,aGDH,aO3FLX,DBLE(PLT),DBLE(EMR),DBLE(FLW)]')


def instrument(entry, crop):
    """Insert guarded, read-only recorder calls. All arguments are INTENT(IN)."""
    what = 'diagnostic hook (SUB_CROP.f90)'
    crop = _replace_once(crop, 'MODULE mod_crop\n  IMPLICIT NONE',
                         'MODULE mod_crop\n  USE mod_driver_diagnostics\n  IMPLICIT NONE', what)
    anchor = '  CALL JUDPLT ('
    crop = _replace_once(crop, anchor,
                         '  IF(diag_enabled) CALL diag_before_crop(PLT,EMR,FLW,DVS,YLDn)\n' + anchor, what)
    anchor = '  IF(PLT .GT. 0 )THEN'
    crop = _replace_once(crop, anchor, '  IF(diag_enabled) CALL diag_planting(PLT)\n' + anchor, what)
    anchor = '  DVS = aGDH / GDHm'
    crop = _replace_once(crop, anchor, anchor + '\n  IF(diag_enabled) CALL diag_thermal(DVR,VF,aGDH,DVS)', what)
    # After the last growth step of the hour (whole statement, any arguments).
    crop = _insert_after_call(crop, 'CALHDI', '        IF(diag_enabled) CALL diag_growth(' +
                              _DIAG_STATE + ',GPP,RSP,TRES,GLF,GST,GSR,GSO,GRT,LLF,LSTR)', what)
    crop = _replace_once(crop, '     CALL JUDHVT(',
                         '     IF(diag_enabled) CALL diag_crop_state(' + _DIAG_STATE +
                         ',YLDn,hDVS,LEFX1,LEFX2,PNCLX1,PNCLX2,DLFX1)\n     CALL JUDHVT(', what)
    crop = _insert_after_call(crop, 'JUDEMR', '     IF(diag_enabled) CALL diag_emergence(' +
                              _DIAG_STATE + ',YLDn)', what)
    anchor = '  IF((PRTLEF+PRTPNC) .GT. 1.D0)THEN'
    crop = _replace_once(crop, anchor, '  IF(diag_enabled) CALL diag_raw_partition(PRTLEF,PRTPNC)\n' + anchor, what)
    anchor = '  CAGSS = CAGCR * PRTSHT'
    crop = _replace_once(crop, anchor,
                         '  IF(diag_enabled) CALL diag_actual_partition(PRTLEF,PRTPNC,PRTSHT)\n' + anchor, what)
    anchor = '     YLDn = YLDn + 1'
    crop = _replace_once(crop, anchor,
                         '     IF(diag_enabled) CALL diag_harvest(YLD(YLDn),SIC(YLDn),SIH(YLDn))\n' + anchor, what)

    what = 'diagnostic hook (generated entry)'
    entry = _replace_once(entry, 'use iso_c_binding\n', 'use iso_c_binding\nuse mod_driver_diagnostics\n', what)
    anchor = '                 DO DOY  = STDD,ENDD'
    entry = _replace_once(entry, anchor, '    IF(diag_enabled) CALL diag_point(p)\n' + anchor, what)
    anchor = '                       YLDv(:)   = outputs(p,1:NYLD,1)'
    entry = _replace_once(entry, anchor,
                          '                       IF(diag_enabled) CALL diag_clock(DOY,HOUR,TRES,WSTRS,WSL,TMP)\n'
                          + anchor, what)
    entry = _insert_after_call(entry, 'SOIL', '                       IF(diag_enabled) CALL diag_tick(' +
                               _DIAG_STATE + ',YLDn,WSTRS,WSL)', what)
    entry = _replace_once(entry, '\n    state(p,1) = PLT',
                          '\n    IF(diag_enabled) CALL diag_end_point()\n    state(p,1) = PLT', what)
    return entry, crop
