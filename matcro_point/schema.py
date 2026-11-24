"""Array layouts shared by the generated Fortran entry and the Python side.

The names are MATCRO variable names. The generator checks them against your
MATCRO.f90 before building, so a new or removed state variable stops the build
instead of silently shifting columns.
"""

# Model state carried between days and years, in native array order.
STATE_SCALARS = ('PLT', 'EMR', 'FLW', 'aGDH', 'aVD', 'DVS', 'aO3FLX', 'LAI', 'ROT',
                 'HGT', 'CDI', 'HDI', 'TAVE', 'TMAX', 'NHED', 'WSH', 'WSO', 'WST',
                 'WLF', 'WRT', 'WAR', 'WIR', 'WDL', 'SLN', 'WSTRS', 'YLDn')
STATE_INTEGERS = ('PLT', 'EMR', 'FLW', 'YLDn')
# (name, length). TAVE5DAY holds 5 days of hourly temperature at TRES=3600.
STATE_ARRAYS = (('WSL', 5), ('TAVE5DAY', 120), ('TMAX5DAY', 5))
TRES_SECONDS = 3600


def state_layout():
    """[(name, first_index, length)] with 0-based first indices."""
    layout, offset = [], 0
    for name in STATE_SCALARS:
        layout.append((name, offset, 1))
        offset += 1
    for name, length in STATE_ARRAYS:
        layout.append((name, offset, length))
        offset += length
    return layout


STATE_SIZE = sum(length for _, _, length in state_layout())

# Optional hourly record: the full carried state after each hourly step (after
# SOIL), followed by these step values in MATCRO's internal units.
HOURLY_EXTRA = ('TMP', 'PRC', 'RSD', 'SHM', 'WND', 'PRS', 'GPP', 'RSP', 'TSP')
HOURLY_EXTRA_UNITS = {'TMP': 'K', 'PRC': 'kg m-2 s-1', 'RSD': 'W m-2', 'SHM': 'kg kg-1',
                      'WND': 'm s-1', 'PRS': 'Pa', 'GPP': 'mol CO2 m-2 s-1',
                      'RSP': 'mol CO2 m-2 s-1', 'TSP': 'kg m-2 s-1'}
HOURLY_SIZE = STATE_SIZE + len(HOURLY_EXTRA)
STEPS_PER_DAY = 86400 // TRES_SECONDS


def state_index(name):
    for item, first, _ in state_layout():
        if item == name:
            return first
    raise KeyError(name)


# Daily forcing columns (model units after any conversion).
FORCING = ('TMP', 'TMX', 'TMN', 'PRC', 'RSD', 'SHM', 'WND', 'PRS', 'OZN')
FORCING_UNITS = {'TMP': 'K', 'TMX': 'K', 'TMN': 'K', 'PRC': 'kg m-2 s-1',
                 'RSD': 'W m-2', 'SHM': 'kg kg-1', 'WND': 'm s-1', 'PRS': 'Pa',
                 'OZN': 'ppb'}
# MATCRO array name -> generated replacement column (1-based in Fortran).
FORCING_ARRAYS = ('INTMP', 'INTMX', 'INTMN', 'INPRC', 'INRSD', 'INSHM', 'INWND',
                  'INPRS', 'INOZN')

# Per-point static inputs.
STATIC = ('SOILTXT', 'PLTDOY', 'HVTDOY', 'GDHm', 'NFERT', 'Vsat')
STATIC_INTEGERS = ('SOILTXT', 'PLTDOY', 'HVTDOY')

# Per-season outputs (slot = MATCRO YLDn harvest index).
OUTPUTS = ('YLD', 'LAImx', 'SIC', 'SIH')

# Crop names accepted by MATCRO; the integer code is the 1-based position.
CROPS = ('Rice', 'Wheat', 'Soybeans', 'Maize', 'Barley')
VERIFIED_CROPS = ('Soybeans',)

DAYS = 365

STATUS = {0: 'inactive', 1: 'completed',
          2: 'invalid static input (soil class, thermal requirement or nitrogen)',
          3: 'missing first-day forcing (value <= -1)',
          4: 'invalid day range'}

# ---- Diagnostics recorder layout (matches fortran/diagnostics.f90) ----
DIAG_STATE = ('dvs lai agb wlf wst wso wrt war wir wdl hgt rot sln cdi hdi nhed '
              'agdh ozone_uptake planted emerged flowered').split()
DIAG_TOTALS = ('gpp_mol_m2 rsp_mol_m2 lai_integral leaf_growth stem_growth '
               'stem_reserve_growth pod_growth root_growth leaf_loss stem_remobilized').split()
DIAG_SHARES = ('leaf_share_raw pod_share_raw leaf_share_actual pod_share_actual '
               'shoot_share_actual stem_share_actual root_share_actual').split()
PERIOD_COLUMNS = (['start_doy', 'start_hour', 'end_doy', 'end_hour', 'duration_days',
                   'season_id', 'active_steps'] + DIAG_STATE + DIAG_TOTALS +
                  [s + '_mean' for s in DIAG_SHARES] +
                  ['normalization_steps', 'wstrs_mean', 'wstrs_min'] +
                  ['wsl_' + str(i) for i in range(1, 6)] +
                  ['lai_max', 'agb_max', 'temperature_min', 'temperature_max'])
EVENT_COLUMNS = (['event_type', 'doy', 'hour', 'season_id'] + DIAG_STATE +
                 ['yield', 'sic', 'sih', 'gpp_mol_m2_season', 'rsp_mol_m2_season',
                  'lai_integral_season', 'lai_peak_season', 'agb_peak_season',
                  'normalization_steps_season'] + DIAG_SHARES + ['wstrs'] +
                 ['wsl_' + str(i) for i in range(1, 6)])
DAILY_DIAG_COLUMNS = ('dvs', 'gdd_daily', 'gdd_accumulated', 'agdh', 'season_id', 'thermal_steps')
EVENT_TYPES = {1: 'planting', 2: 'emergence', 3: 'flowering', 4: 'seed_filling',
               5: 'pod_allocation_start', 6: 'pod_allocation_full',
               7: 'senescence_start', 8: 'leaf_allocation_turn', 9: 'harvest'}
MAX_PERIODS = 400
MAX_EVENTS = 32
SEASON_CARRY = 6
