"""Locate and fingerprint your own copy of the MATCRO source.

This repository never contains MATCRO source code. Builds read it from the
directory you name and compare its files with the revisions whose generated
entry has been reviewed (``reviewed_sources.json``).

Hashes are taken over *normalized* text (UTF-8 BOM removed, CRLF/CR -> LF), so
the same Git commit gives the same fingerprint on Windows and Linux checkouts.
"""
import hashlib
import json
import subprocess
from pathlib import Path

REQUIRED = ('MATCRO.f90', 'FNC.f90', 'SUB_TINTERP.f90', 'SUB_RAD.f90', 'SUB_PHSYN.f90',
            'SUB_CROP.f90', 'SUB_SOIL.f90', 'param.inc')
# Compiled into the kernel, in dependency order (generated files are added around them).
COMPILED = ('FNC.f90', 'SUB_TINTERP.f90', 'SUB_RAD.f90', 'SUB_PHSYN.f90', 'SUB_CROP.f90',
            'SUB_SOIL.f90')
REVIEWED_FILE = Path(__file__).with_name('reviewed_sources.json')


class SourceError(ValueError):
    pass


def normalized_text(path):
    data = Path(path).read_bytes()
    if data.startswith(b'\xef\xbb\xbf'):
        data = data[3:]
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        text = data.decode('latin-1')
    return text.replace('\r\n', '\n').replace('\r', '\n')


def normalized_sha256(path):
    return hashlib.sha256(normalized_text(path).encode('utf-8')).hexdigest()


def find_src(path):
    """Accept the repository root or its SRC directory."""
    path = Path(path).expanduser().resolve()
    for candidate in (path, path / 'SRC'):
        if candidate.is_dir() and all((candidate / name).is_file() for name in REQUIRED):
            return candidate
    missing = [name for name in REQUIRED if not (path / 'SRC' / name).is_file()
               and not (path / name).is_file()]
    raise SourceError('Not a MATCRO source directory: %s (missing %s)' % (path, ', '.join(missing)))


def fingerprint(src):
    """{file name: normalized SHA256} for every Fortran/include file in SRC."""
    src = find_src(src)
    files = sorted(p for p in src.iterdir()
                   if p.is_file() and p.suffix.lower() in ('.f90', '.f', '.inc'))
    return {p.name: normalized_sha256(p) for p in files}


def git_state(src):
    """(commit, dirty) for the checkout containing SRC, or (None, None)."""
    src = find_src(src)
    def git(*args):
        return subprocess.run(['git', '-c', 'safe.directory=*', '-C', str(src)] + list(args),
                              capture_output=True, text=True)
    try:
        head = git('rev-parse', 'HEAD')
    except OSError:
        return None, None
    if head.returncode:
        return None, None
    status = git('status', '--porcelain', '--', '.')
    dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    return head.stdout.strip(), dirty


def reviewed_sources():
    return json.loads(REVIEWED_FILE.read_text(encoding='utf-8'))['reviewed']


def check(src):
    """Describe a MATCRO source tree and whether it matches a reviewed revision."""
    src = find_src(src)
    files = fingerprint(src)
    commit, dirty = git_state(src)
    match, nearest, nearest_diff = None, None, None
    for entry in reviewed_sources():
        diff = sorted(set(entry['files']) ^ set(files) |
                      {n for n in set(entry['files']) & set(files) if entry['files'][n] != files[n]})
        if not diff:
            match = entry
            break
        if nearest_diff is None or len(diff) < len(nearest_diff):
            nearest, nearest_diff = entry, diff
    return {'src': str(src), 'files': files, 'git_commit': commit, 'git_dirty': dirty,
            'reviewed': match['id'] if match else None,
            'nearest_reviewed': None if match else (nearest['id'] if nearest else None),
            'differs_from_nearest': [] if match else (nearest_diff or [])}
