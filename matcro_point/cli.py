"""Command line: python -m matcro_point <command> --help

Every command prints JSON on stdout (progress goes to stderr), so the output can
be read by scripts and AI assistants.
"""
import argparse
import os
import json
import sys
from pathlib import Path

from . import __version__


def _print(value):
    print(json.dumps(value, indent=2, default=str))


def cmd_check_source(args):
    from . import build
    info = build.assess(args.matcro_src)
    _print(info)
    return 0 if info['status'] in ('reviewed', 'science_modified') else 1


def cmd_compilers(args):
    from . import compilers
    found = [c.describe() for c in compilers.available()]
    _print({'compilers': found, 'default_from_environment': os.environ.get(compilers.ENV_DEFAULT)})
    return 0


def cmd_build(args):
    from . import build
    directory = build.build(args.matcro_src, compiler=args.compiler, root=args.build_root,
                            bounds_check=not args.no_bounds_check,
                            allow_unreviewed=args.allow_unreviewed, rebuild=args.rebuild)
    record = json.loads((directory / build.RECORD).read_text(encoding='utf-8'))
    _print({'build_dir': str(directory), 'review_status': record['matcro']['review_status'],
            'base_reviewed': record['matcro']['base_reviewed'],
            'changed_files': record['matcro']['changed_files'],
            'git_commit': record['matcro']['git_commit'], 'compiler': record['compiler'],
            'process_switches': dict((s['environment'], {'values': sorted(s['values']), 'default': next(
                label for label, on in s['values'].items() if on == s['default'])})
                for s in record['contract']['process_switches'])})
    return 0


def cmd_selftest(args):
    from . import selftest
    from .kernel import Kernel
    report = selftest.run(Kernel(args.build), args.params)
    _print(report)
    return 0 if report['passed'] else 1


def cmd_check_inputs(args):
    from . import checks
    from .formats import station_csv
    case = station_csv.load_case(args.folder, args.params, setting=args.setting)
    findings = checks.check_case(case)
    _print({'case': case.label, 'errors': checks.errors(findings),
            'warnings': [f for f in findings if f['severity'] == 'warning']})
    return 1 if checks.errors(findings) else 0


def cmd_run_station(args):
    from .formats import station_csv
    from .kernel import Kernel
    from .point import run_point
    kernel = Kernel(args.build)
    case = station_csv.load_case(args.folder, args.params, setting=args.setting,
                                 names=kernel.parameter_names)
    for item in args.process or []:
        name, sep, value = item.partition('=')
        if not sep:
            raise ValueError('--process expects NAME=VALUE, got %r' % item)
        case.processes[name.strip()] = value.strip()
    result = run_point(kernel, case, hourly=bool(args.hourly),
                       allow_unverified_crop=args.allow_unverified_crop, checks=not args.skip_checks)
    if args.daily:
        result.write_csv(args.daily)
    if args.hourly:
        result.write_hourly_csv(args.hourly)
    summary = result.summary()
    if args.summary:
        Path(args.summary).write_text(json.dumps(summary, indent=2), encoding='utf-8')
    _print(summary)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog='matcro-point', description=__doc__)
    parser.add_argument('--version', action='version', version=__version__)
    sub = parser.add_subparsers(dest='command')

    p = sub.add_parser('check-source', help='fingerprint a MATCRO source tree and test the generator rules')
    p.add_argument('--matcro-src', required=True,
                   help='MATCRO repository root, or its source directory (src/ or SRC/)')
    p.set_defaults(func=cmd_check_source)

    p = sub.add_parser('compilers', help='list installed Fortran compilers')
    p.set_defaults(func=cmd_compilers)

    p = sub.add_parser('build', help='generate and compile the kernel library')
    p.add_argument('--matcro-src', required=True)
    p.add_argument('--compiler', default='auto',
                   help='gfortran, ifx, ifort or a full path; auto = $MATCRO_POINT_COMPILER, '
                        'else the only installed compiler')
    p.add_argument('--build-root', help='parent of build directories (default: per-user cache)')
    p.add_argument('--no-bounds-check', action='store_true', help='faster; omit array bounds checks')
    p.add_argument('--allow-unreviewed', action='store_true',
                   help='development only: build a MATCRO revision that has not been reviewed')
    p.add_argument('--rebuild', action='store_true')
    p.set_defaults(func=cmd_build)

    p = sub.add_parser('selftest', help='consistency checks on a synthetic point')
    p.add_argument('--build', required=True, help='build directory printed by `build`')
    p.add_argument('--params', required=True,
                   help='crop parameter file, e.g. <MATCRO>/params/crop/Soybeans.txt (older: PRM/)')
    p.set_defaults(func=cmd_selftest)

    p = sub.add_parser('check-inputs', help='plausibility checks of a station folder without running')
    p.add_argument('--folder', required=True)
    p.add_argument('--params', required=True)
    p.add_argument('--setting', help='setting file (default: <folder>/setting_original.txt)')
    p.set_defaults(func=cmd_check_inputs)

    p = sub.add_parser('run-station', help='run one station folder (meteo.csv, site.csv, setting file)')
    p.add_argument('--build', required=True)
    p.add_argument('--folder', required=True)
    p.add_argument('--params', required=True)
    p.add_argument('--setting', help='setting file (default: <folder>/setting_original.txt)')
    p.add_argument('--daily', help='write the daily table to this CSV')
    p.add_argument('--hourly', help='also record every hourly step and write it to this CSV')
    p.add_argument('--summary', help='write the summary JSON here as well')
    p.add_argument('--allow-unverified-crop', action='store_true')
    p.add_argument('--skip-checks', action='store_true', help='run even if input plausibility checks fail')
    p.add_argument('--process', action='append', metavar='NAME=VALUE',
                   help='MATCRO process switch, e.g. MATCRO_C3_LIMITATION=min (repeatable; '
                        'environment variables are not read)')
    p.set_defaults(func=cmd_run_station)

    args = parser.parse_args(argv)
    if not getattr(args, 'func', None):
        parser.print_help()
        return 2
    try:
        return args.func(args)
    except (ValueError, RuntimeError, OSError) as exc:
        print('error: %s' % exc, file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
