"""Run the synthetic station example, plus a one-parameter variation.

    python examples/synthetic_station/run_example.py --build <build dir> \
        --params <your MATCRO>/params/crop/Soybeans.txt [--out example_output]

Writes daily tables (CSV) and a summary JSON to --out, and prints the summary.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from matcro_point.formats import station_csv  # noqa: E402
from matcro_point.kernel import Kernel  # noqa: E402
from matcro_point.point import run_point  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--build', required=True)
    parser.add_argument('--params', required=True, help='crop parameter file from your own MATCRO copy')
    parser.add_argument('--out', default='example_output')
    args = parser.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)

    kernel = Kernel(args.build)
    case = station_csv.load_case(HERE, args.params, setting=HERE / 'setting.txt',
                                 names=kernel.parameter_names)
    baseline = run_point(kernel, case)
    baseline.write_csv(out / 'baseline_daily.csv')

    # The same point with a steeper specific-leaf-weight curve (SLWX + 20 %).
    varied = case.params.copy()
    varied['SLWX'] = case.params['SLWX'] * 1.2
    case.params, case.label = varied, 'synthetic SLWX x1.2'
    changed = run_point(kernel, case)
    changed.write_csv(out / 'slwx_x1.2_daily.csv')

    def short(summary):
        harvest = summary['harvests'][0] if summary['harvests'] else {}
        return {'yield_kg_ha': harvest.get('yld'), 'max_lai': harvest.get('laimx'),
                'emergence_doy': summary['emergence_doy'], 'flowering_doy': summary['flowering_doy'],
                'harvest_doy': summary['harvest_doy']}
    report = {'baseline': short(baseline.summary()), 'slwx_x1.2': short(changed.summary()),
              'build': {'matcro_reviewed': kernel.record['matcro']['reviewed'],
                        'compiler': kernel.record['compiler']['version']},
              'parameter_file': str(args.params), 'note': 'Synthetic weather; not a result about any real place.'}
    (out / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
