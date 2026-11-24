"""Find a Fortran compiler and form the command that builds the kernel library.

Supported: gfortran (Linux, macOS, Windows/MinGW), Intel ifx and classic ifort
(Linux, Windows). Intel compilers do not support macOS; use gfortran there.

Default flags reproduce earlier verified builds:
- gfortran: ``-O2 -ffree-line-length-none -fcheck=bounds -fbacktrace``
- Intel on Windows: ``/O2 /fp:precise /check:bounds /traceback /libs:static``
- Intel on Linux: ``-O2 -fp-model precise -check bounds -traceback``
Different compilers or flags give slightly different floating-point results;
compare runs only within one build unless you have measured the difference.
"""
import os
import platform
import shutil
import subprocess
import tempfile
from pathlib import Path

KINDS = ('gfortran', 'ifx', 'ifort')


class CompilerError(RuntimeError):
    pass


class Compiler(object):
    def __init__(self, kind, path, env, version):
        self.kind, self.path, self.env, self.version = kind, path, env, version

    @property
    def runtime_dirs(self):
        """Directories that may hold runtime DLLs needed when loading the library."""
        folders = [str(Path(self.path).parent)]
        if os.name == 'nt':
            folders += [p for p in self.env.get('PATH', '').split(os.pathsep)
                        if 'intel' in p.lower() and Path(p).is_dir()]
        seen = []
        for folder in folders:
            if folder not in seen:
                seen.append(folder)
        return seen

    def describe(self):
        return {'kind': self.kind, 'path': self.path, 'version': self.version}


def library_name():
    if os.name == 'nt':
        return 'matcro_kernel.dll'
    if platform.system() == 'Darwin':
        return 'libmatcro_kernel.dylib'
    return 'libmatcro_kernel.so'


def _kind_of(name):
    stem = Path(name).name.lower()
    for kind in KINDS:
        if stem.startswith(kind):
            return kind
    raise CompilerError('Cannot tell the compiler type from %r; name it gfortran, ifx or ifort' % name)


def _visual_studio_vcvars():
    """vcvars64.bat of the newest Visual Studio with C++ tools (ifx needs its linker)."""
    vswhere = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / \
        'Microsoft Visual Studio' / 'Installer' / 'vswhere.exe'
    if not vswhere.is_file():
        return None
    result = subprocess.run([str(vswhere), '-latest', '-products', '*', '-requires',
                             'Microsoft.VisualStudio.Component.VC.Tools.x86.x64',
                             '-property', 'installationPath'], capture_output=True, text=True)
    root = result.stdout.strip().splitlines()
    vcvars = Path(root[0]) / 'VC' / 'Auxiliary' / 'Build' / 'vcvars64.bat' if root else None
    return vcvars if vcvars and vcvars.is_file() else None


def _intel_windows_env():
    """Environment after Visual Studio vcvars64 and the Intel compiler vars.bat."""
    roots = [os.environ.get('ONEAPI_ROOT'), r'C:\Program Files (x86)\Intel\oneAPI',
             r'C:\Program Files\Intel\oneAPI']
    for root in filter(None, roots):
        intel = Path(root) / 'compiler' / 'latest' / 'env' / 'vars.bat'
        if not intel.is_file():
            continue
        vcvars = _visual_studio_vcvars()
        lines = ['@echo off']
        if vcvars:
            lines.append('call "%s" >nul' % vcvars)
        lines += ['call "%s" intel64 >nul' % intel, 'set']
        script = Path(tempfile.mkdtemp(prefix='matcro-point-')) / 'intel_env.cmd'
        script.write_text('\r\n'.join(lines) + '\r\n', encoding='mbcs')
        try:
            # /u makes cmd write the `set` output as UTF-16, so non-ASCII paths survive.
            result = subprocess.run(['cmd', '/d', '/u', '/c', str(script)], capture_output=True)
        finally:
            shutil.rmtree(str(script.parent), ignore_errors=True)
        env = {}
        for line in result.stdout.decode('utf-16-le', errors='replace').splitlines():
            key, sep, value = line.partition('=')
            if sep and key:
                env[key] = value
        if result.returncode == 0 and env.get('PATH'):
            return env
        raise CompilerError('Intel environment setup failed: %s' % intel)
    return None


def _version(kind, path, env):
    args = ['/QV'] if (kind != 'gfortran' and os.name == 'nt') else ['--version']
    try:
        result = subprocess.run([path] + args, capture_output=True, env=env)
    except OSError as exc:
        raise CompilerError('Cannot run %s: %s' % (path, exc))
    text = (result.stdout + result.stderr).decode('utf-8', errors='replace')
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return lines[0] if lines else 'unknown'


ENV_DEFAULT = 'MATCRO_POINT_COMPILER'


def _locate(candidate):
    """Compiler for one name or path, or None when it is not installed."""
    kind = _kind_of(candidate)
    env = dict(os.environ)
    path = candidate if Path(candidate).is_file() else shutil.which(candidate)
    if path is None and os.name == 'nt' and kind != 'gfortran':
        intel = _intel_windows_env()
        if intel:
            env = intel
            path = shutil.which(candidate, path=env.get('PATH'))
    if path is None:
        return None
    path = str(Path(path).resolve())
    if kind == 'gfortran' or os.name != 'nt':
        env['PATH'] = str(Path(path).parent) + os.pathsep + env.get('PATH', '')
    elif 'LIB' not in env:
        intel = _intel_windows_env()
        if intel:
            env = intel
    return Compiler(kind, path, env, _version(kind, path, env))


def available():
    """Every supported compiler found on PATH (or the Windows oneAPI location)."""
    return [c for c in (_locate(kind) for kind in KINDS) if c is not None]


def find(spec='auto'):
    """Return a Compiler for a name, a path, or 'auto'.

    'auto' uses $MATCRO_POINT_COMPILER when set; otherwise it succeeds only when
    exactly one compiler is installed. With several, it refuses and lists them,
    because the choice changes results slightly and should be deliberate.
    """
    spec = spec or 'auto'
    if spec == 'auto' and os.environ.get(ENV_DEFAULT):
        spec = os.environ[ENV_DEFAULT]
    if spec != 'auto':
        found = _locate(spec)
        if found is None:
            raise CompilerError('Fortran compiler %r not found. See docs/compilers.md.' % spec)
        return found
    found = available()
    if len(found) == 1:
        return found[0]
    if not found:
        raise CompilerError('No Fortran compiler found. Install gfortran (see docs/compilers.md) '
                            'or pass --compiler with the full path.')
    listing = '; '.join('%s: %s (%s)' % (c.kind, c.path, c.version) for c in found)
    raise CompilerError('Several Fortran compilers found (%s). Choose one with --compiler, or set %s.'
                        % (listing, ENV_DEFAULT))


def command(compiler, sources, include_dir, module_dir, library, bounds_check=True):
    """Compiler command line that links all sources into one shared library."""
    sources = [str(s) for s in sources]
    if compiler.kind == 'gfortran':
        cmd = [compiler.path, '-shared', '-O2', '-ffree-line-length-none']
        if bounds_check:
            cmd.append('-fcheck=bounds')
        cmd += ['-fbacktrace', '-I' + str(include_dir), '-J' + str(module_dir)]
        if os.name == 'nt':
            cmd += ['-static-libgfortran', '-static-libgcc']
        else:
            cmd.append('-fPIC')
        return cmd + sources + ['-o', str(library)]
    if os.name == 'nt':
        cmd = [compiler.path, '/nologo', '/dll', '/O2', '/fp:precise']
        if bounds_check:
            cmd.append('/check:bounds')
        cmd += ['/traceback', '/libs:static', '/I' + str(include_dir), '/module:' + str(module_dir)]
        return cmd + sources + ['/exe:' + str(library)]
    cmd = [compiler.path, '-shared', '-fPIC', '-O2', '-fp-model', 'precise']
    if bounds_check:
        cmd += ['-check', 'bounds']
    cmd += ['-traceback', '-I' + str(include_dir), '-module', str(module_dir)]
    return cmd + sources + ['-o', str(library)]
