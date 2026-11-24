"""Generate the native single-point entry from your own MATCRO source.

The point/day/hour loop and all scientific module calls are *extracted* from
your ``SRC/MATCRO.f90``; this module only holds the extraction rules. The
generated Fortran is written into the build directory, never into this
repository, because it contains MATCRO code.

Every rule is anchored on statements of the reviewed MATCRO revision. When the
source changes so that an anchor no longer matches, generation stops with
``SourceChanged`` naming the statement: review the upstream change, then update
these rules (see docs/upgrading.md). Matching anchors are a guard, not a proof
of scientific equivalence; the regression tests are the second guard.
"""
import hashlib
import json
import re

from . import __version__, schema

GENERATOR_VERSION = 2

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
    """
    check_state_transfer(main)
    check_caller_contract(main)
    tidy = lambda text: '\n'.join(l.rstrip() for l in text.splitlines() if l.strip())
    material = {'loop': tidy(_raw_loop(main)), 'declarations': tidy(_declarations(main)),
                'parameters': parameter_names(main), 'initial_state': initial_state(main),
                'initial_outputs': initial_outputs(main)}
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
    # Optional hourly record after the last scientific call of each step.
    soil = list(re.finditer(r'\n( *)CALL SOIL\([^\n]*', loop))
    if len(soil) != 1:
        raise SourceChanged('daily loop: expected one CALL SOIL per step, found %d' % len(soil))
    extra = ['      point_hourly(p,DOY,IHOUR,%d) = %s' % (schema.STATE_SIZE + i, name)
             for i, name in enumerate(schema.HOURLY_EXTRA, 1)]
    hourly = ('\n    if(associated(point_hourly)) then\n' +
              _state_assignments('point_hourly(p,DOY,IHOUR,', '      ') + '\n' + '\n'.join(extra) +
              '\n    end if')
    k = soil[0].end()
    return loop[:k] + hourly + loop[k:]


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


ENTRY = '''! Generated by matcro_point {package_version} (generator {generator_version}).
! Contains code extracted from your SRC/MATCRO.f90. It is written only into your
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
subroutine mp_layout(nparam,nstate,nforcing,nstatic,noutput,ndays,nhourly) bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: mp_layout
  integer(c_int), intent(out) :: nparam,nstate,nforcing,nstatic,noutput,ndays,nhourly
  nparam={nparam}
  nstate={nstate}
  nforcing={nforcing}
  nstatic={nstatic}
  noutput={noutput}
  ndays=365
  nhourly={nhourly}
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
                        co2ppm,wnd_hgt,parameters,latitude,longitude,static,forcing,active, &
                        state,outputs,status) bind(C)
!DEC$ ATTRIBUTES DLLEXPORT :: matcro_range
  integer(c_int), value :: npoints, nyld, year, styr, enyr, initialize, irr
  integer(c_int), value :: crop_code, start_doy, end_doy
  real(c_double), value :: co2ppm, wnd_hgt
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
    params = '\n'.join('  %s = %s' % (name, ('INT(parameters(%d))' % i) if name.upper() == 'VN'
                                      else 'parameters(%d)' % i)
                       for i, name in enumerate(names, 1))
    entry = ENTRY.format(
        package_version=__version__, generator_version=GENERATOR_VERSION,
        main_sha256=hashlib.sha256(main.encode('utf-8')).hexdigest(),
        nparam=len(names), nstate=schema.STATE_SIZE, nforcing=len(schema.FORCING),
        nstatic=len(schema.STATIC), noutput=len(schema.OUTPUTS), nhourly=schema.HOURLY_SIZE,
        declarations=_declarations(main), crop_select=_crop_select(), params=params,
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
                'tres_seconds': schema.TRES_SECONDS}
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
    anchor = '        CALL CALHDI(HDI,TMAX,NHED,TMP,DVS,hDVS,HOUR,TRES,CRP_NAME,FLW,TMAX5DAY)'
    crop = _replace_once(crop, anchor, anchor + '\n        IF(diag_enabled) CALL diag_growth(' +
                         _DIAG_STATE + ',GPP,RSP,TRES,GLF,GST,GSR,GSO,GRT,LLF,LSTR)', what)
    crop = _replace_once(crop, '     CALL JUDHVT(',
                         '     IF(diag_enabled) CALL diag_crop_state(' + _DIAG_STATE +
                         ',YLDn,hDVS,LEFX1,LEFX2,PNCLX1,PNCLX2,DLFX1)\n     CALL JUDHVT(', what)
    anchor = '     CALL JUDEMR( WLF, WST,WRT, WAR,DVS, EMR            )'
    crop = _replace_once(crop, anchor, anchor + '\n     IF(diag_enabled) CALL diag_emergence(' +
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
    anchor = ('                       CALL SOIL(WSTRS,WSL,TSP*EL,PRC,ROT,IRR,GMMSL,TRES,INT(static(p,1)),'
              'TMP,PRS,WND,SHM,HGT,PLT,ILON,ILAT,CRP_NAME)')
    entry = _replace_once(entry, anchor, anchor + '\n                       IF(diag_enabled) CALL diag_tick(' +
                          _DIAG_STATE + ',YLDn,WSTRS,WSL)', what)
    entry = _replace_once(entry, '\n    state(p,1) = PLT',
                          '\n    IF(diag_enabled) CALL diag_end_point()\n    state(p,1) = PLT', what)
    return entry, crop
