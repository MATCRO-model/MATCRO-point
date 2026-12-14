"""Build the kernel library from your own MATCRO source.

A build directory holds everything derived from your MATCRO copy: normalized
source copies, the generated entry, compiler objects, the library and
``build_record.json``. It lives outside this repository (see default_root()).
The directory name contains a hash of the source fingerprint, generated code,
compiler and flags, so a changed input never reuses an old library.
"""
import datetime
import hashlib
import json
import locale
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__, compilers, generate, source

PACKAGE = Path(__file__).resolve().parent
RECORD = 'build_record.json'


def default_root():
    """MATCRO_POINT_BUILDS, else the per-user cache directory."""
    if os.environ.get('MATCRO_POINT_BUILDS'):
        return Path(os.environ['MATCRO_POINT_BUILDS']).expanduser()
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    elif platform.system() == 'Darwin':
        base = Path.home() / 'Library' / 'Caches'
    else:
        base = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
    return base / 'matcro-point' / 'builds'


def sha256_file(path):
    digest = hashlib.sha256()
    with open(str(path), 'rb') as handle:
        for block in iter(lambda: handle.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def _sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def _write(path, text):
    # Path.write_text(newline=) needs Python 3.10; keep LF on every platform.
    with open(str(path), 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)


def valid_build(directory):
    record_path = Path(directory) / RECORD
    if not record_path.is_file():
        return False
    record = json.loads(record_path.read_text(encoding='utf-8'))
    library = Path(directory) / record['library']
    return library.is_file() and sha256_file(library) == record['library_sha256']


SCIENCE_FILES_NOT_COMPILED = ('SUB_IO.f90',)


def assess(matcro_src):
    """Review status of a MATCRO source tree.

    - ``reviewed``: every file equals a reviewed revision.
    - ``science_modified``: what the generator takes from MATCRO.f90 equals a
      reviewed revision (same extraction fingerprint) and every generator anchor
      matches, but other files or other parts of MATCRO.f90 differ. Typical for
      research branches that change science modules; builds are allowed and the
      changed files are recorded in the build and in every run summary.
    - ``unreviewed``: the extracted main-program code differs from every reviewed
      revision, or an anchor no longer matches. Needs review (docs/upgrading.md).
    """
    info = source.check(matcro_src)
    files = source.source_files(matcro_src)
    main = source.normalized_text(files['MATCRO.f90'])
    try:
        generate.generate(main, source.normalized_text(files['SUB_CROP.f90']))
        info['extraction_sha256'] = generate.extraction_fingerprint(main)
        info['generator_rules'] = 'match'
    except generate.SourceChanged as exc:
        info['extraction_sha256'] = None
        info['generator_rules'] = 'changed: %s' % exc
    try:
        info['compiled_files'] = source.compile_order(
            dict((name, source.normalized_text(path)) for name, path in files.items()))
    except source.SourceError as exc:
        info['compiled_files'] = None
        if info['generator_rules'] == 'match':
            info['generator_rules'] = 'changed: %s' % exc
    info['base_reviewed'], info['changed_files'] = info['reviewed'], []
    info['changed_files_not_compiled'] = []
    if info['reviewed'] and info['generator_rules'] == 'match':
        info['status'] = 'reviewed'
        return info
    base = None
    if info['extraction_sha256']:
        base = next((e for e in source.reviewed_sources()
                     if e.get('extraction_sha256') == info['extraction_sha256']), None)
    if base is None:
        info['status'] = 'unreviewed'
        return info
    info['status'] = 'science_modified'
    info['base_reviewed'] = base['id']
    info['changed_files'] = sorted(set(base['files']) ^ set(info['files']) |
                                   set(n for n in set(base['files']) & set(info['files'])
                                       if base['files'][n] != info['files'][n]))
    info['changed_files_not_compiled'] = [n for n in info['changed_files'] if n in SCIENCE_FILES_NOT_COMPILED]
    return info


def build(matcro_src, compiler='auto', root=None, bounds_check=True, allow_unreviewed=False,
          rebuild=False, log=None):
    """Generate, compile and record a kernel. Returns the build directory."""
    log = log or (lambda message: print(message, file=sys.stderr))
    info = assess(matcro_src)
    if info['status'] == 'unreviewed' and not allow_unreviewed:
        raise source.SourceError(
            'The main-program code that MATCRO-point extracts differs from every reviewed revision '
            '(nearest: %s; differing files: %s; generator rules: %s). Review the change and the '
            'generator rules first (docs/upgrading.md). For development only, pass --allow-unreviewed; '
            'the build record will say so.'
            % (info['nearest_reviewed'], ', '.join(info['differs_from_nearest']) or 'unknown',
               info['generator_rules']))
    if info['status'] == 'science_modified':
        log('Note: science files differ from reviewed revision %s: %s. The extracted main program '
            'is unchanged, so building is allowed; results are labelled science_modified.'
            % (info['base_reviewed'], ', '.join(info['changed_files'])))
        if info['changed_files_not_compiled']:
            log('Note: %s is not compiled by MATCRO-point (Python does the input reading); '
                'changes there have no effect here.' % ', '.join(info['changed_files_not_compiled']))
    paths = source.source_files(matcro_src)
    texts = dict((name, source.normalized_text(path)) for name, path in paths.items())
    entry, crop, contract = generate.generate(texts['MATCRO.f90'], texts['SUB_CROP.f90'])
    compiled = source.compile_order(texts)
    diagnostics = (PACKAGE / 'fortran' / 'diagnostics.f90').read_text(encoding='utf-8')
    generated = {'diagnostics.f90': diagnostics, 'instrumented_SUB_CROP.f90': crop,
                 'matcro_point_entry.f90': entry}
    chosen = compilers.find(compiler)
    profile = {'bounds_check': bool(bounds_check)}
    key_material = json.dumps({
        'package': __version__, 'generator': generate.GENERATOR_VERSION,
        'source': info['files'], 'generated': {k: _sha(v) for k, v in generated.items()},
        'compiler': [chosen.kind, chosen.version], 'profile': profile,
        'platform': [sys.platform, platform.machine()]}, sort_keys=True)
    key = hashlib.sha256(key_material.encode('utf-8')).hexdigest()[:12]
    root = Path(root).expanduser() if root else default_root()
    target = (root / ('%s-%s' % (chosen.kind, key))).resolve()
    if not rebuild and valid_build(target):
        log('Reusing build: %s' % target)
        return target

    work = target.with_name(target.name + '.partial')
    if work.exists():
        shutil.rmtree(str(work))
    (work / 'source').mkdir(parents=True)
    (work / 'generated').mkdir()
    for name, text in texts.items():
        _write(work / 'source' / name, text)
    for name, text in generated.items():
        _write(work / 'generated' / name, text)
    sources = [work / 'generated' / 'diagnostics.f90']
    sources += [work / 'generated' / 'instrumented_SUB_CROP.f90' if name == 'SUB_CROP.f90'
                else work / 'source' / name for name in compiled]
    sources.append(work / 'generated' / 'matcro_point_entry.f90')
    library = work / compilers.library_name()
    command = compilers.command(chosen, sources, work / 'source', work, library, bounds_check)
    log('Compiling with %s (%s)' % (chosen.kind, chosen.version))
    result = subprocess.run(command, cwd=str(work), env=chosen.env, capture_output=True)
    raw = result.stdout + result.stderr
    try:
        output = raw.decode('utf-8')
    except UnicodeDecodeError:  # compiler messages in the system code page
        output = raw.decode(locale.getpreferredencoding(False), errors='replace')
    (work / 'build.log').write_text(' '.join(command) + '\n\n' + output, encoding='utf-8')
    if result.returncode or not library.is_file():
        raise compilers.CompilerError('Compilation failed; see %s' % (work / 'build.log'))

    record = {
        'schema': 1, 'package_version': __version__, 'generator_version': generate.GENERATOR_VERSION,
        'created_utc': datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(),
        'platform': {'system': platform.system(), 'machine': platform.machine(),
                     'python': platform.python_version()},
        'matcro': {'src': info['src'], 'git_commit': info['git_commit'], 'git_dirty': info['git_dirty'],
                   'review_status': info['status'] if info['status'] != 'unreviewed' else 'unreviewed (allowed)',
                   'reviewed': info['reviewed'], 'base_reviewed': info['base_reviewed'],
                   'changed_files': info['changed_files'], 'extraction_sha256': info['extraction_sha256'],
                   'files': info['files'], 'compiled_files': compiled},
        'compiler': chosen.describe(), 'profile': profile,
        'command': [str(part).replace(str(work), '<build>') for part in command],
        'runtime_dirs': chosen.runtime_dirs,
        'generated_sha256': {k: _sha(v) for k, v in generated.items()},
        'library': library.name, 'library_sha256': sha256_file(library),
        'contract': contract}
    (work / RECORD).write_text(json.dumps(record, indent=2), encoding='utf-8')
    if target.exists():
        shutil.rmtree(str(target))
    work.rename(target)
    log('Built: %s' % target)
    return target
