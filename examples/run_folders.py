"""Run every station folder inside a directory and summarize.

    python examples/run_folders.py --data examples/synthetic_sites --build <build dir> \
        --params <your MATCRO>/params/crop/Soybeans.txt [--out <output dir>]

A station folder holds meteo.csv, site.csv, setting.txt and co2_<year>.txt.
Writes <name>_daily.csv per folder and summary.json into --out (default: --data).
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from matcro_point.formats import station_csv  # noqa: E402
from matcro_point.kernel import Kernel  # noqa: E402
from matcro_point.point import run_point  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data', required=True, help='directory containing station folders')
    parser.add_argument('--build', required=True)
    parser.add_argument('--params', required=True)
    parser.add_argument('--out', help='output directory (default: --data)')
    args = parser.parse_args()
    data = Path(args.data)
    out = Path(args.out) if args.out else data
    out.mkdir(parents=True, exist_ok=True)
    kernel = Kernel(args.build)
    rows = []
    for folder in sorted(p for p in data.iterdir() if (p / 'meteo.csv').is_file()):
        case = station_csv.load_case(folder, args.params, setting=folder / 'setting.txt',
                                     names=kernel.parameter_names)
        result = run_point(kernel, case)
        result.write_csv(out / ('%s_daily.csv' % folder.name))
        s = result.summary()
        harvest = s['harvests'][0] if s['harvests'] else {}
        rows.append({'point': folder.name, 'latitude': case.latitude, 'longitude': case.longitude,
                     'planting_doy': s['planting_doy'], 'flowering_doy': s['flowering_doy'],
                     'harvest_doy': s['harvest_doy'], 'yield_kg_ha': harvest.get('yld'),
                     'max_lai': harvest.get('laimx'), 'warnings': [w['code'] for w in result.warnings]})
    report = {'build': {'compiler': kernel.record['compiler']['version'],
                        'matcro': kernel.record['matcro']['review_status'],
                        'base_reviewed': kernel.record['matcro']['base_reviewed']},
              'parameter_file': str(args.params), 'points': rows}
    (out / 'summary.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('%-20s %7s %7s %5s %5s %5s %9s %6s  %s' % ('point', 'lat', 'lon', 'plant', 'flow', 'harv',
                                                    'yield', 'LAImx', 'warnings'))
    for r in rows:
        print('%-20s %7.3f %7.3f %5s %5s %5s %9.1f %6.2f  %s' % (
            r['point'], r['latitude'], r['longitude'], int(r['planting_doy'] or 0), int(r['flowering_doy'] or 0),
            int(r['harvest_doy'] or 0), r['yield_kg_ha'] or float('nan'), r['max_lai'] or float('nan'),
            ','.join(r['warnings']) or '-'))


if __name__ == '__main__':
    main()
