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
    """MATCRO_RUNNER_BUILDS, else the per-user cache directory."""
    if os.environ.get('MATCRO_RUNNER_BUILDS'):
        return Path(os.environ['MATCRO_RUNNER_BUILDS']).expanduser()
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    elif platform.system() == 'Darwin':
        base = Path.home() / 'Library' / 'Caches'
    else:
        base = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
    return base / 'matcro-runner' / 'builds'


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


def build(matcro_src, compiler='auto', root=None, bounds_check=True, allow_unreviewed=False,
          rebuild=False, log=None):
    """Generate, compile and record a kernel. Returns the build directory."""
    log = log or (lambda message: print(message, file=sys.stderr))
    info = source.check(matcro_src)
    if not info['reviewed'] and not allow_unreviewed:
        raise source.SourceError(
            'This MATCRO source does not match a reviewed revision (nearest: %s; differing files: %s). '
            'Review the upstream change and the generator rules first (docs/upgrading.md). '
            'For development only, pass --allow-unreviewed; the build record will say so.'
            % (info['nearest_reviewed'], ', '.join(info['differs_from_nearest']) or 'unknown'))
    src = Path(info['src'])
    texts = {name: source.normalized_text(src / name) for name in info['files']}
    entry, crop, contract = generate.generate(texts['MATCRO.f90'], texts['SUB_CROP.f90'])
    diagnostics = (PACKAGE / 'fortran' / 'diagnostics.f90').read_text(encoding='utf-8')
    generated = {'diagnostics.f90': diagnostics, 'instrumented_SUB_CROP.f90': crop,
                 'matcro_runner_entry.f90': entry}
    chosen = compilers.find(compiler)
    profile = {'bounds_check': bool(bounds_check)}
    key_material = json.dumps({
        'runner': __version__, 'generator': generate.GENERATOR_VERSION,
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
                else work / 'source' / name for name in source.COMPILED]
    sources.append(work / 'generated' / 'matcro_runner_entry.f90')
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
        'schema': 1, 'runner_version': __version__, 'generator_version': generate.GENERATOR_VERSION,
        'created_utc': datetime.datetime.now(datetime.timezone.utc).replace(microsecond=0).isoformat(),
        'platform': {'system': platform.system(), 'machine': platform.machine(),
                     'python': platform.python_version()},
        'matcro': {'src': info['src'], 'git_commit': info['git_commit'], 'git_dirty': info['git_dirty'],
                   'reviewed': info['reviewed'], 'files': info['files']},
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
