"""Build and self-test against your own MATCRO source.

Skipped unless MATCRO_SRC points at a MATCRO checkout. Optional:
MATCRO_POINT_COMPILER (auto, gfortran, ifx, ifort or a path), MATCRO_POINT_BUILDS
(build cache), MATCRO_PARAMS (crop file; default <MATCRO_SRC>/PRM/Soybeans.txt).
"""
import os
import unittest
from pathlib import Path

from matcro_point import build, generate, selftest, source
from matcro_point.kernel import Kernel

SRC = os.environ.get('MATCRO_SRC')


@unittest.skipUnless(SRC, 'set MATCRO_SRC to run tests against MATCRO source')
class WithMatcro(unittest.TestCase):
    def test_generator_rules_match(self):
        src = source.find_src(SRC)
        entry, crop, contract = generate.generate(source.normalized_text(src / 'MATCRO.f90'),
                                                  source.normalized_text(src / 'SUB_CROP.f90'))
        self.assertIn('subroutine matcro_range', entry)
        self.assertIn('USE mod_driver_diagnostics', crop)
        self.assertEqual(len(contract['state_layout']), 29)

    def test_review_status_of_modified_copies(self):
        import shutil, tempfile
        from matcro_point import build as builder
        self.assertEqual(builder.assess(SRC)['status'], 'reviewed')
        work = Path(tempfile.mkdtemp())
        try:
            shutil.copytree(str(source.find_src(SRC)), str(work / 'SRC'))
            phsyn = work / 'SRC' / 'SUB_PHSYN.f90'
            phsyn.write_text(source.normalized_text(phsyn) + '\n! local science edit\n', encoding='utf-8')
            info = builder.assess(work)
            self.assertEqual(info['status'], 'science_modified')
            self.assertEqual(info['changed_files'], ['SUB_PHSYN.f90'])
            main = work / 'SRC' / 'MATCRO.f90'
            text = source.normalized_text(main)
            self.assertEqual(text.count('WND=MAX(WND,0.001D0)'), 1)
            main.write_text(text.replace('WND=MAX(WND,0.001D0)', 'WND=MAX(WND,0.002D0)'), encoding='utf-8')
            self.assertEqual(builder.assess(work)['status'], 'unreviewed')
            with self.assertRaises(source.SourceError):
                builder.build(work, compiler=os.environ.get('MATCRO_POINT_COMPILER', 'auto'))
        finally:
            shutil.rmtree(str(work), ignore_errors=True)

    def test_build_and_selftest(self):
        directory = build.build(SRC, compiler=os.environ.get('MATCRO_POINT_COMPILER', 'auto'),
                                allow_unreviewed=bool(os.environ.get('MATCRO_ALLOW_UNREVIEWED')))
        params = os.environ.get('MATCRO_PARAMS') or str(Path(SRC) / 'PRM' / 'Soybeans.txt')
        kernel = Kernel(directory)
        report = selftest.run(kernel, params)
        self.assertTrue(report['passed'], report)
        with self.assertRaises(RuntimeError):     # record size above the limit is refused
            kernel.run(year=2001, params=[0.0] * kernel.nparam, latitude=[36.0] * 3, longitude=[138.0] * 3,
                       static=[[3, 140, 300, 36000, 30, 0]] * 3, forcing=[[[0.0] * 9] * 365] * 3,
                       co2_ppm=400, wind_height_m=10, memory_limit_bytes=1)


if __name__ == '__main__':
    unittest.main()
