"""Build and self-test against your own MATCRO source.

Skipped unless MATCRO_SRC points at a MATCRO checkout. Optional:
MATCRO_POINT_COMPILER (auto, gfortran, ifx, ifort or a path), MATCRO_POINT_BUILDS
(build cache), MATCRO_PARAMS (crop file; default params/crop/Soybeans.txt or
PRM/Soybeans.txt of MATCRO_SRC), MATCRO_ALLOW_UNREVIEWED=1 to build a revision
that is not in reviewed_sources.json.
"""
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from matcro_point import build, generate, selftest, source
from matcro_point.kernel import Kernel

SRC = os.environ.get('MATCRO_SRC')


@unittest.skipUnless(SRC, 'set MATCRO_SRC to run tests against MATCRO source')
class WithMatcro(unittest.TestCase):
    def test_generator_rules_match(self):
        files = source.source_files(SRC)
        entry, crop, contract = generate.generate(source.normalized_text(files['MATCRO.f90']),
                                                  source.normalized_text(files['SUB_CROP.f90']))
        self.assertIn('subroutine matcro_range', entry)
        self.assertIn('USE mod_driver_diagnostics', crop)
        self.assertEqual(len(contract['state_layout']), 29)

    def test_review_status_of_modified_copies(self):
        base = build.assess(SRC)
        self.assertEqual(base['generator_rules'], 'match')
        work = Path(tempfile.mkdtemp())
        try:
            (work / 'SRC').mkdir()
            for name, path in source.source_files(SRC).items():
                shutil.copyfile(str(path), str(work / 'SRC' / name))
            phsyn = work / 'SRC' / 'SUB_PHSYN.f90'
            phsyn.write_text(source.normalized_text(phsyn) + '\n! local science edit\n', encoding='utf-8')
            info = build.assess(work)
            if base['status'] == 'reviewed':
                self.assertEqual(info['status'], 'science_modified')
                self.assertEqual(info['changed_files'], ['SUB_PHSYN.f90'])
            else:
                self.assertEqual(info['status'], base['status'])
            self.assertEqual(info['extraction_sha256'], base['extraction_sha256'])
            main = work / 'SRC' / 'MATCRO.f90'
            text = source.normalized_text(main)
            self.assertEqual(text.count('WND=MAX(WND,0.001D0)'), 1)
            main.write_text(text.replace('WND=MAX(WND,0.001D0)', 'WND=MAX(WND,0.002D0)'), encoding='utf-8')
            self.assertEqual(build.assess(work)['status'], 'unreviewed')
            with self.assertRaises(source.SourceError):
                build.build(work, compiler=os.environ.get('MATCRO_POINT_COMPILER', 'auto'))
        finally:
            shutil.rmtree(str(work), ignore_errors=True)

    def test_build_and_selftest(self):
        directory = build.build(SRC, compiler=os.environ.get('MATCRO_POINT_COMPILER', 'auto'),
                                allow_unreviewed=bool(os.environ.get('MATCRO_ALLOW_UNREVIEWED')))
        params = os.environ.get('MATCRO_PARAMS') or str(source.crop_parameter_file(SRC))
        kernel = Kernel(directory)
        report = selftest.run(kernel, params)
        self.assertTrue(report['passed'], report)
        with self.assertRaises(RuntimeError):     # record size above the limit is refused
            kernel.run(year=2001, params=[0.0] * kernel.nparam, latitude=[36.0] * 3, longitude=[138.0] * 3,
                       static=[[3, 140, 300, 36000, 30, 0]] * 3, forcing=[[[0.0] * 9] * 365] * 3,
                       co2_ppm=400, wind_height_m=10, memory_limit_bytes=1)
        with self.assertRaises(RuntimeError):     # unknown process switch
            kernel.process_settings({'MATCRO_NO_SUCH_SWITCH': 'on'})


if __name__ == '__main__':
    unittest.main()
