"""Tests that need neither MATCRO source nor a Fortran compiler."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from matcro_point import cli, generate, schema, source
from matcro_point.formats import station_csv
from matcro_point.params import CropParameters


class Temp(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def tearDown(self):
        shutil.rmtree(str(self.dir), ignore_errors=True)


class ParameterFiles(Temp):
    def test_round_trip_and_names(self):
        path = self.dir / 'p.txt'
        path.write_text('AAA       1.5D0\nVN        1\nLEVX1     2.25D-1\n', encoding='utf-8')
        params = CropParameters.read(path, ['a', 'VN', 'LEFX1'])
        self.assertEqual(params['LEFX1'], 0.225)
        self.assertEqual(params['LEVX1'], 0.225)
        changed = params.copy(LEFX1=0.123456789012345)
        changed.write(self.dir / 'q.txt')
        again = CropParameters.read(self.dir / 'q.txt', ['a', 'VN', 'LEFX1'])
        self.assertAlmostEqual(again['LEFX1'], 0.123456789012345, places=13)
        self.assertEqual(again['VN'], 1)
        self.assertEqual(params['LEFX1'], 0.225, 'copy must not modify the original')

    def test_wrong_length(self):
        path = self.dir / 'p.txt'
        path.write_text('AAA       1.5D0\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            CropParameters.read(path, ['a', 'b'])


class SourceFingerprint(Temp):
    def test_line_endings_do_not_change_hash(self):
        src = self.dir / 'SRC'
        src.mkdir()
        for name in source.REQUIRED:
            (src / name).write_bytes(b'! ' + name.encode() + b'\r\nline\r\n')
        crlf = source.fingerprint(self.dir)
        for name in source.REQUIRED:
            (src / name).write_bytes(b'\xef\xbb\xbf! ' + name.encode() + b'\nline\n')
        self.assertEqual(crlf, source.fingerprint(src))
        self.assertIsNone(source.check(src)['reviewed'])

    def test_missing_files(self):
        with self.assertRaises(source.SourceError):
            source.find_src(self.dir)

    def test_reviewed_list_is_well_formed(self):
        for entry in source.reviewed_sources():
            self.assertTrue(set(source.REQUIRED) <= set(entry['files']))
            self.assertTrue(all(len(h) == 64 for h in entry['files'].values()))


class GeneratorGuards(unittest.TestCase):
    def test_changed_source_is_rejected(self):
        with self.assertRaises(generate.SourceChanged):
            generate.generate('PROGRAM MATCRO\nEND PROGRAM\n', 'MODULE mod_crop\n  IMPLICIT NONE\n')

    def test_parameter_names(self):
        names = generate.parameter_names('  CALL RDPRM(CRP_FILE,g1w,g0w,&\n   VN,PLTDIF)\n')
        self.assertEqual(names, ['g1w', 'g0w', 'VN', 'PLTDIF'])

    def test_state_layout(self):
        self.assertEqual(schema.STATE_SIZE, 156)
        self.assertEqual(schema.state_index('YLDn'), 25)
        self.assertEqual(len(schema.PERIOD_COLUMNS), 57)
        self.assertEqual(len(schema.EVENT_COLUMNS), 47)


class StationFolder(Temp):
    def test_conversions_and_cell_centre(self):
        lines = ['%-15s%s' % pair for pair in [
            ('STYR', '2013'), ('ENYR', '2013'), ('STDOY', '121'), ('ENDOY', '365'), ('WEST', '140.0'),
            ('WERES', '0.25'), ('SOUTH', '35.0'), ('NSRES', '0.5'), ('IRR', '0'), ('CRP_Name', 'Soybeans'),
            ('TMP_ADD', '273.15'), ('PRC_MUL', '0.00001157407'), ('WND_HGT', '10.0')]]
        (self.dir / 'setting_original.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        rows = ['year,doy,TMP,TMX,TMN,PRC,RSD,SHM,WND,PRS,OZN'] + \
            ['2013,%d,20,25,15,2,200,0.01,2,101325,0' % d for d in range(1, 366)]
        (self.dir / 'meteo.csv').write_text('\n'.join(rows) + '\n', encoding='utf-8')
        (self.dir / 'site.csv').write_text('PLT,HVT,GDDm,SOIL,NFERT,LND,Vsat\n133,272,36000,3,30,1,0\n',
                                           encoding='utf-8')
        (self.dir / 'co2_2013.txt').write_text('396.5\n', encoding='utf-8')
        names = ['p%d' % i for i in range(3)]
        (self.dir / 'p.txt').write_text('\n'.join('X%-9d1.0D0' % i for i in range(3)) + '\n', encoding='utf-8')
        case = station_csv.load_case(self.dir, self.dir / 'p.txt', names=names)
        self.assertEqual((case.year, case.start_doy, case.end_doy), (2013, 121, 365))
        self.assertEqual(case.longitude, 140.0 + 0.25 - 0.125)
        self.assertEqual(case.latitude, 35.25)
        self.assertEqual(case.forcing[0, 0], 20 + 273.15)
        self.assertEqual(case.forcing[0, 3], 2 * 0.00001157407)
        self.assertEqual((case.soil_class, case.planting_doy, case.co2_ppm), (3, 133, 396.5))
        case.validate()
        self.assertEqual(len(case.fingerprint()), 64)


class SyntheticExample(unittest.TestCase):
    def test_example_folder_loads(self):
        folder = Path(__file__).resolve().parents[1] / 'examples' / 'synthetic_station'
        names = ['p%d' % i for i in range(3)]
        params = CropParameters(np.ones(3), ['X0', 'X1', 'X2'], names)
        case = station_csv.load_case(folder, params, setting=folder / 'setting.txt')
        case.validate()
        self.assertEqual((case.year, case.start_doy, case.end_doy, case.planting_doy), (2001, 1, 365, 140))
        self.assertEqual((case.longitude, case.latitude), (138.0, 36.0))
        self.assertAlmostEqual(case.forcing[3, 3], 12.0 / 86400.0)   # day 4 rain in kg m-2 s-1
        self.assertAlmostEqual(case.forcing[0, 0] - 273.15, 5.239894, places=6)


class SyntheticSites(unittest.TestCase):
    def test_sites_load_and_pass_checks(self):
        from matcro_point import checks
        root = Path(__file__).resolve().parents[1] / 'examples' / 'synthetic_sites'
        params = CropParameters(np.zeros(3), ['A', 'B', 'PLTDIF'], ['a', 'b', 'PLTDIF'])
        for name in ('north', 'central', 'south'):
            case = station_csv.load_case(root / name, params, setting=root / name / 'setting.txt')
            case.validate()
            self.assertEqual(checks.check_case(case), [], name)


class InputChecks(unittest.TestCase):
    def setUp(self):
        folder = Path(__file__).resolve().parents[1] / 'examples' / 'synthetic_station'
        names = ['p%d' % i for i in range(3)]
        self.case = station_csv.load_case(folder, CropParameters(np.zeros(3), ['A', 'B', 'PLTDIF'], names),
                                          setting=folder / 'setting.txt')

    def codes(self, change):
        import copy
        from matcro_point import checks
        case = copy.deepcopy(self.case)
        change(case)
        return set(f['code'] for f in checks.check_case(case))

    def test_clean_example_has_no_findings(self):
        self.assertEqual(self.codes(lambda c: None), set())

    def test_detects_common_mistakes(self):
        f = lambda col, factor: (lambda c: c.forcing.__setitem__((slice(None), col), c.forcing[:, col] * factor))
        self.assertIn('units_TMP', self.codes(lambda c: c.forcing.__setitem__(
            (slice(None), slice(0, 3)), c.forcing[:, :3] - 273.15)))
        self.assertIn('units_PRC', self.codes(f(3, 86400)))
        self.assertIn('units_RSD', self.codes(f(4, 86400 / 1e6)))
        self.assertIn('units_PRS', self.codes(f(7, 0.01)))
        self.assertIn('humidity_above_saturation', self.codes(f(5, 3.0)))
        self.assertIn('tmax_below_tmin', self.codes(lambda c: c.forcing.__setitem__(
            (slice(None), [1, 2]), c.forcing[:, [2, 1]])))
        self.assertIn('season_out_of_phase', self.codes(lambda c: setattr(c, 'forcing', np.roll(c.forcing, 182, 0))))
        self.assertIn('radiation_above_top_of_atmosphere', self.codes(lambda c: setattr(c, 'latitude', 70.0)))
        self.assertIn('missing_TMP', self.codes(lambda c: c.forcing.__setitem__((200, 0), np.nan)))
        self.assertIn('thermal_requirement_units', self.codes(lambda c: setattr(c, 'thermal_requirement', 1500.0)))
        self.assertIn('pltdif_nonzero', self.codes(lambda c: setattr(c, 'params', c.params.copy(PLTDIF=10))))


class CommandLine(unittest.TestCase):
    def test_help_exits_cleanly(self):
        with self.assertRaises(SystemExit) as caught:
            cli.main(['--help'])
        self.assertEqual(caught.exception.code, 0)


if __name__ == '__main__':
    unittest.main()
