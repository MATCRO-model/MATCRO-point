"""Locate and fingerprint your own copy of the MATCRO source.

This repository never contains MATCRO source code. Builds read it from the
directory you name and compare its files with the revisions whose generated
entry has been reviewed (``reviewed_sources.json``).

Two repository layouts are recognized: ``src/`` with ``include/param.inc``
(MATCRO) and a single ``SRC/`` that also holds ``param.inc`` (older research
repositories). Files are identified by name only, so the same file gives the
same fingerprint in either layout.

Hashes are taken over *normalized* text (UTF-8 BOM removed, CRLF/CR -> LF), so
the same Git commit gives the same fingerprint on Windows and Linux checkouts.
"""
import hashlib
import json
import re
import subprocess
from collections import OrderedDict
from pathlib import Path

REQUIRED = ('MATCRO.f90', 'FNC.f90', 'SUB_TINTERP.f90', 'SUB_RAD.f90', 'SUB_PHSYN.f90',
            'SUB_CROP.f90', 'SUB_SOIL.f90', 'param.inc')
# Never compiled: the main program (its loop is extracted instead) and the NetCDF input/output.
NOT_COMPILED = ('MATCRO.f90', 'SUB_IO.f90')
# Preferred order among files whose modules do not depend on each other.
PREFERRED_ORDER = ('FNC.f90', 'SUB_TINTERP.f90', 'SUB_RAD.f90', 'SUB_PHSYN.f90', 'SUB_CROP.f90',
                   'SUB_SOIL.f90')
INTRINSIC_MODULES = ('iso_c_binding', 'iso_fortran_env', 'ieee_arithmetic', 'ieee_exceptions',
                     'ieee_features', 'omp_lib', 'omp_lib_kinds')
SOURCE_DIRS = ('src', 'SRC')
INCLUDE_DIRS = ('include',)
PARAMETER_DIRS = (('params', 'crop'), ('PRM',))
SOURCE_SUFFIXES = ('.f90', '.f', '.inc')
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


def _tree(src):
    """{file name: path} of a source directory and the include directory beside it."""
    files = OrderedDict()
    for path in sorted(src.iterdir()):
        if path.is_file() and path.suffix.lower() in SOURCE_SUFFIXES:
            files[path.name] = path
    for name in INCLUDE_DIRS:
        include = src.parent / name
        if not include.is_dir() or include.resolve() == src.resolve():
            continue
        for path in sorted(include.iterdir()):
            if path.is_file() and path.suffix.lower() == '.inc':
                if path.name in files:
                    raise SourceError('%s exists in both %s and %s' % (path.name, src, include))
                files[path.name] = path
    return files


def _candidates(path):
    yield path
    for name in SOURCE_DIRS:
        yield path / name


def locate(path):
    """(source directory, {file name: path}) for a repository root or its source directory."""
    path = Path(path).expanduser().resolve()
    best = None
    for candidate in _candidates(path):
        if not (candidate / 'MATCRO.f90').is_file():
            continue
        files = _tree(candidate)
        if all(name in files for name in REQUIRED):
            return candidate, files
        best = best or (candidate, files)
    if best:
        missing = [name for name in REQUIRED if name not in best[1]]
    else:
        missing = ['MATCRO.f90 (looked in %s)' % ', '.join(str(c) for c in _candidates(path))]
    raise SourceError('Not a MATCRO source directory: %s (missing %s)' % (path, ', '.join(missing)))


def find_src(path):
    """The directory holding MATCRO.f90 (accepts the repository root or that directory)."""
    return locate(path)[0]


def source_files(path):
    """{file name: path} of every Fortran and include file MATCRO-point reads."""
    return locate(path)[1]


def repository_root(path):
    src = find_src(path)
    return src.parent if src.name in SOURCE_DIRS else src


def crop_parameter_file(path, crop='Soybeans'):
    """The crop parameter file in a MATCRO checkout (params/crop/ or PRM/), or None."""
    root = repository_root(path)
    for parts in PARAMETER_DIRS:
        candidate = root.joinpath(*parts) / ('%s.txt' % crop)
        if candidate.is_file():
            return candidate
    return None


def fingerprint(src):
    """{file name: normalized SHA256} for every Fortran/include file."""
    return OrderedDict((name, normalized_sha256(p)) for name, p in sorted(source_files(src).items()))


def git_state(src):
    """(commit, dirty) for the checkout containing the source, or (None, None)."""
    folders = sorted(set(str(p.parent) for p in source_files(src).values()))

    def git(*args):
        return subprocess.run(['git', '-c', 'safe.directory=*', '-C', folders[0]] + list(args),
                              capture_output=True, text=True)
    try:
        head = git('rev-parse', 'HEAD')
    except OSError:
        return None, None
    if head.returncode:
        return None, None
    status = git('status', '--porcelain', '--', *folders)
    dirty = bool(status.stdout.strip()) if status.returncode == 0 else None
    return head.stdout.strip(), dirty


def reviewed_sources():
    return json.loads(REVIEWED_FILE.read_text(encoding='utf-8'))['reviewed']


def code_lines(text):
    """Fortran text without comments (outside strings) and without blank lines."""
    lines = []
    for line in text.splitlines():
        quote, cut = None, len(line)
        for i, char in enumerate(line):
            if quote:
                if char == quote:
                    quote = None
            elif char in '\'"':
                quote = char
            elif char == '!':
                cut = i
                break
        if line[:cut].strip():
            lines.append(line[:cut])
    return '\n'.join(lines)


def compile_order(texts):
    """Files to compile, ordered so that every module is compiled before its users.

    ``texts`` maps file names to normalized text. MATCRO.f90 and SUB_IO.f90 are
    never compiled; a compiled file that needs a module from them, or one that
    no file provides, stops the build.
    """
    provides, needs = {}, OrderedDict()
    for name, text in texts.items():
        if not name.lower().endswith(('.f90', '.f')):
            continue
        code = code_lines(text)
        modules = [m.lower() for m in re.findall(r'^\s*MODULE\s+(\w+)\s*$', code, re.M | re.I)
                   if m.lower() != 'procedure']
        for module in modules:
            provides[module] = name
        uses = set(m.lower() for m in re.findall(r'^\s*USE\b\s*(?:,\s*\w+\s*)?(?:::)?\s*(\w+)',
                                                code, re.M | re.I))
        needs[name] = uses - set(modules) - set(INTRINSIC_MODULES)
    compiled = [n for n in needs if n not in NOT_COMPILED]
    deps = {}
    for name in compiled:
        deps[name] = set()
        for module in sorted(needs[name]):
            owner = provides.get(module)
            if owner is None or owner in NOT_COMPILED:
                raise SourceError('%s uses module %s, which %s' % (
                    name, module, ('is in %s (not compiled by MATCRO-point)' % owner) if owner
                    else 'no MATCRO source file provides'))
            deps[name].add(owner)
    rank = lambda n: (PREFERRED_ORDER.index(n) if n in PREFERRED_ORDER else len(PREFERRED_ORDER), n)
    order, pending = [], sorted(compiled, key=rank)
    while pending:
        ready = [n for n in pending if deps[n] <= set(order)]
        if not ready:
            raise SourceError('Circular module dependencies among %s' % ', '.join(pending))
        order.append(ready[0])
        pending.remove(ready[0])
    return order


def check(src):
    """Describe a MATCRO source tree and whether it matches a reviewed revision."""
    folder = find_src(src)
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
    return {'src': str(folder), 'files': files, 'git_commit': commit, 'git_dirty': dirty,
            'reviewed': match['id'] if match else None,
            'nearest_reviewed': None if match else (nearest['id'] if nearest else None),
            'differs_from_nearest': [] if match else (nearest_diff or [])}
