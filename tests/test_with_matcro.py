"""Build and self-test against your own MATCRO source.

Skipped unless MATCRO_SRC points at a MATCRO checkout. Optional:
MATCRO_RUNNER_COMPILER (auto, gfortran, ifx, ifort or a path), MATCRO_RUNNER_BUILDS
(build cache), MATCRO_PARAMS (crop file; default <MATCRO_SRC>/PRM/Soybeans.txt).
"""
import os
import unittest
from pathlib import Path

from matcro_runner import build, generate, selftest, source
from matcro_runner.kernel import Kernel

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

    def test_build_and_selftest(self):
        directory = build.build(SRC, compiler=os.environ.get('MATCRO_RUNNER_COMPILER', 'auto'),
                                allow_unreviewed=bool(os.environ.get('MATCRO_ALLOW_UNREVIEWED')))
        params = os.environ.get('MATCRO_PARAMS') or str(Path(SRC) / 'PRM' / 'Soybeans.txt')
        report = selftest.run(Kernel(directory), params)
        self.assertTrue(report['passed'], report)


if __name__ == '__main__':
    unittest.main()
