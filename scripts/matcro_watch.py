"""Check whether a MATCRO revision still works with MATCRO-point, and report it.

    python scripts/matcro_watch.py check --matcro-src <MATCRO checkout> --out report.json
    python scripts/matcro_watch.py notify --report report.json --repo <owner/name>

``check`` runs the same steps as a user would: check-source, build (an
unreviewed revision is built anyway, as with --allow-unreviewed) and selftest
with the crop parameter file of the checkout. The outcome is

- ``compatible``: the revision is reviewed, or only differs from a reviewed one
  outside the code MATCRO-point extracts (``science_modified``), and the build
  and selftest pass;
- ``needs_review``: build and selftest pass, but the extracted main-program
  code (daily loop, declarations, state, parameters, process switches) differs
  from every reviewed revision. Results may still be right; follow
  docs/upgrading.md before relying on them;
- ``incompatible``: a generator rule no longer matches, the build or the
  selftest fails, or the parameter file is missing.

The report names files, rules and commits but contains no MATCRO code;
compiler output stays in the build directory. It is safe for public logs.

``notify`` keeps one open GitHub issue (label ``matcro-watch``) up to date with
the ``gh`` command-line tool: it opens it on a problem, comments when the
problem changes, and closes it when MATCRO is compatible again. It writes
``matcro-watch-state/fail`` when the workflow run should fail (always for
``incompatible``, once per new ``needs_review`` state) and
``matcro-watch-state/done`` when the report was handled.
"""
import argparse
import datetime
import json
import os
import subprocess
import sys
import traceback
from collections import OrderedDict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LABEL = 'matcro-watch'
MARKER = '<!-- matcro-watch-state: %s -->'
STATE_DIR = Path('matcro-watch-state')


def _git_head(folder):
    try:
        result = subprocess.run(['git', '-c', 'safe.directory=*', '-C', str(folder), 'rev-parse', 'HEAD'],
                                capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.strip() or None


def check(args):
    from matcro_point import __version__, build, compilers, generate, selftest, source
    from matcro_point.kernel import Kernel

    report = OrderedDict([
        ('outcome', None), ('stage', None), ('detail', None),
        ('matcro_repository', args.repository), ('matcro_commit', None),
        ('point_commit', _git_head(ROOT)), ('point_version', __version__),
        ('generator_version', generate.GENERATOR_VERSION),
        ('checked_utc', datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat()),
        ('run_url', args.run_url)])

    def finish(outcome, stage=None, detail=None):
        report['outcome'], report['stage'], report['detail'] = outcome, stage, detail
        return report

    def run():
        try:
            info = build.assess(args.matcro_src)
        except source.SourceError as exc:
            return finish('incompatible', 'source layout', str(exc).replace(str(Path(args.matcro_src).resolve()),
                                                                           '<MATCRO>'))
        report['matcro_commit'] = info['git_commit']
        for key in ('status', 'reviewed', 'base_reviewed', 'nearest_reviewed', 'differs_from_nearest',
                    'changed_files', 'generator_rules', 'extraction_sha256', 'compiled_files'):
            report[key] = info.get(key)
        if info['generator_rules'] != 'match':
            return finish('incompatible', 'generator rules', info['generator_rules'])
        params = args.params or source.crop_parameter_file(args.matcro_src, 'Soybeans')
        if not params or not Path(params).is_file():
            return finish('incompatible', 'crop parameter file',
                          'Soybeans.txt not found under %s' % ' or '.join(
                              '/'.join(p) for p in source.PARAMETER_DIRS))
        log = lambda message: print(message, file=sys.stderr)
        try:
            directory = build.build(args.matcro_src, compiler=args.compiler, root=args.build_root,
                                    allow_unreviewed=True, log=log)
        except compilers.CompilerError as exc:
            # Never copy the compiler log: it quotes MATCRO source lines.
            stage = 'compile' if 'Compilation failed' in str(exc) else 'compiler'
            return finish('incompatible', stage, 'Compilation failed; build locally with '
                          '`python -m matcro_point build --allow-unreviewed` to see the log'
                          if stage == 'compile' else str(exc))
        except source.SourceError as exc:
            return finish('incompatible', 'build', str(exc))
        record = json.loads((directory / build.RECORD).read_text(encoding='utf-8'))
        report['compiler'] = '%s %s' % (record['compiler']['kind'], record['compiler']['version'])
        report['process_switches'] = OrderedDict(
            (s['environment'], next(label for label, on in s['values'].items() if on == s['default']))
            for s in record['contract']['process_switches'])
        try:
            result = selftest.run(Kernel(directory), str(params))
        except Exception as exc:     # any failure of the kernel or the parameter file
            return finish('incompatible', 'selftest', '%s: %s' % (type(exc).__name__, exc))
        report['selftest'] = result['checks']
        report['synthetic_yield'] = result['synthetic_yield']
        if not result['passed']:
            failed = [name for name, ok in result['checks'].items() if not ok]
            return finish('incompatible', 'selftest', 'failed: %s' % ', '.join(failed))
        if info['status'] in ('reviewed', 'science_modified'):
            return finish('compatible')
        return finish('needs_review', 'review',
                      'The main-program code that MATCRO-point extracts differs from every reviewed '
                      'revision (nearest: %s). Build and selftest pass; review the change '
                      '(docs/upgrading.md) before relying on results.' % info['nearest_reviewed'])

    try:
        run()
    except Exception as exc:
        traceback.print_exc()
        finish('incompatible', 'internal error', '%s: %s' % (type(exc).__name__, exc))
    text = json.dumps(report, indent=2, default=str)
    if args.out:
        Path(args.out).write_text(text + '\n', encoding='utf-8')
    if args.markdown:
        Path(args.markdown).write_text(markdown(report), encoding='utf-8')
    print(text)
    order = ['compatible', 'needs_review', 'incompatible']
    if args.fail_on != 'never' and order.index(report['outcome']) >= order.index(args.fail_on):
        return 1
    return 0


TITLES = {'incompatible': 'MATCRO-point is incompatible with MATCRO %s',
          'needs_review': 'MATCRO %s changed code that MATCRO-point extracts: review needed',
          'compatible': 'MATCRO %s works with MATCRO-point'}


def markdown(report):
    commit = (report.get('matcro_commit') or 'unknown')[:7]
    lines = ['### %s' % (TITLES[report['outcome']] % commit), '',
             '| | |', '|---|---|',
             '| Outcome | **%s** |' % report['outcome'],
             '| MATCRO | `%s` %s |' % (report.get('matcro_commit'), report.get('matcro_repository') or ''),
             '| MATCRO-point | `%s` (generator %s) |' % (report.get('point_commit'), report.get('generator_version'))]
    if report.get('status'):
        lines.append('| Review status | %s (nearest reviewed: %s) |' % (
            report['status'], report.get('reviewed') or report.get('base_reviewed') or
            report.get('nearest_reviewed')))
    if report.get('differs_from_nearest'):
        lines.append('| Files differing from it | %s |' % ', '.join(report['differs_from_nearest']))
    if report.get('stage'):
        lines.append('| Stage | %s |' % report['stage'])
    if report.get('detail'):
        lines.append('| Detail | %s |' % str(report['detail']).replace('|', '\\|').replace('\n', ' '))
    if report.get('compiler'):
        lines.append('| Compiler | %s |' % report['compiler'])
    if report.get('process_switches'):
        lines.append('| Process switches (defaults) | %s |' % ', '.join(
            '%s=%s' % item for item in report['process_switches'].items()))
    if report.get('selftest'):
        lines.append('| Selftest | %s |' % ', '.join(
            '%s %s' % ('pass' if ok else '**FAIL**', name) for name, ok in report['selftest'].items()))
    if report.get('run_url'):
        lines.append('| Run | %s |' % report['run_url'])
    lines += ['', 'Checked %s. To reproduce: `python scripts/matcro_watch.py check --matcro-src '
              '<your MATCRO checkout at this commit>`; what to do next: docs/upgrading.md.'
              % report.get('checked_utc')]
    return '\n'.join(lines) + '\n'


def _gh(*args, **kwargs):
    result = subprocess.run(['gh'] + list(args), capture_output=True, text=True, **kwargs)
    if result.returncode:
        raise RuntimeError('gh %s failed: %s' % (' '.join(args[:2]), result.stderr.strip()))
    return result.stdout


def _state_of(body):
    start = body.find(MARKER.split('%s')[0])
    if start < 0:
        return {}
    end = body.find(' -->', start)
    try:
        return json.loads(body[start + len(MARKER.split('%s')[0]):end])
    except ValueError:
        return {}


def notify(args):
    report = json.loads(Path(args.report).read_text(encoding='utf-8'))
    STATE_DIR.mkdir(exist_ok=True)
    fail = STATE_DIR / 'fail'
    if fail.exists():
        fail.unlink()
    outcome = report['outcome']
    commit = (report.get('matcro_commit') or 'unknown')[:7]
    problem = {'outcome': outcome, 'stage': report.get('stage'),
               'extraction': report.get('extraction_sha256'), 'detail': report.get('detail'),
               'commit': report.get('matcro_commit')}
    repo = ['--repo', args.repo]
    _gh('label', 'create', LABEL, '--color', 'D93F0B', '--force',
        '--description', 'MATCRO revision that does not work with MATCRO-point as reviewed', *repo)
    issues = json.loads(_gh('issue', 'list', '--label', LABEL, '--state', 'open', '--limit', '1',
                            '--json', 'number,body', *repo))
    current = issues[0] if issues else None
    text = markdown(report)
    mention = ('\n\ncc %s' % args.mention.strip()) if args.mention and args.mention.strip() else ''
    if outcome == 'compatible':
        if current:
            _gh('issue', 'close', str(current['number']), '--comment',
                'MATCRO `%s` works with MATCRO-point again.\n\n%s' % (commit, text), *repo)
            print('Closed issue #%d' % current['number'])
        (STATE_DIR / 'done').write_text(outcome + '\n', encoding='utf-8')
        return 0
    body = text + '\n' + MARKER % json.dumps(problem, sort_keys=True)
    title = TITLES[outcome] % commit
    if current:
        previous = _state_of(current['body'])
        changed = any(previous.get(k) != problem[k] for k in ('outcome', 'stage', 'extraction', 'detail'))
        _gh('issue', 'edit', str(current['number']), '--title', title, '--body', body, *repo)
        if changed:
            _gh('issue', 'comment', str(current['number']), '--body',
                'The problem changed with MATCRO `%s`:\n\n%s%s' % (commit, text, mention), *repo)
        print('Updated issue #%d%s' % (current['number'], ' (new problem)' if changed else ''))
    else:
        changed = True
        url = _gh('issue', 'create', '--title', title, '--label', LABEL, '--body', body + mention, *repo)
        print('Opened %s' % url.strip())
    if outcome == 'incompatible' or changed:
        fail.write_text('%s at MATCRO %s: %s\n' % (outcome, commit, report.get('detail')), encoding='utf-8')
    (STATE_DIR / 'done').write_text(outcome + '\n', encoding='utf-8')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest='command')
    p = sub.add_parser('check', help='check one MATCRO checkout; prints the JSON report')
    p.add_argument('--matcro-src', required=True)
    p.add_argument('--compiler', default=os.environ.get('MATCRO_POINT_COMPILER') or 'auto')
    p.add_argument('--params', help='crop parameter file (default: Soybeans.txt of the checkout)')
    p.add_argument('--build-root', help='parent of build directories (default: per-user cache)')
    p.add_argument('--repository', help='MATCRO repository name, for the report')
    p.add_argument('--run-url', help='link to this check, for the report')
    p.add_argument('--out', help='write the JSON report here')
    p.add_argument('--markdown', help='write a Markdown summary here')
    p.add_argument('--fail-on', choices=['never', 'needs_review', 'incompatible'], default='never',
                   help='exit 1 at this outcome or worse (default: never)')
    p.set_defaults(func=check)
    p = sub.add_parser('notify', help='open, update or close the GitHub issue (needs gh and GH_TOKEN)')
    p.add_argument('--report', required=True)
    p.add_argument('--repo', required=True, help='owner/name of the repository for the issue')
    p.add_argument('--mention', help='GitHub user(s) to notify, e.g. "@name"')
    p.set_defaults(func=notify)
    args = parser.parse_args(argv)
    if not getattr(args, 'func', None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == '__main__':
    sys.exit(main())
