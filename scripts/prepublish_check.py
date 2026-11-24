"""Scan this repository before publishing it.

    python scripts/prepublish_check.py --matcro-src /path/to/MATCRO-developmental

Reports, with file and line:
1. absolute local paths and e-mail addresses (other than no-reply addresses);
2. words listed in the git-ignored file ``.prepublish-deny.txt`` (one per line:
   your user names, host names, internal project names ...);
3. lines that reproduce a MATCRO source statement (compared after removing
   whitespace and case; statements shorter than 25 characters are ignored);
4. tracked Fortran, library or data files that should not be here.
Commit messages are scanned for 1 and 2 as well.
Exit status 0 means nothing was found. Findings in category 3 inside
matcro_point/generate.py are the anchor statements; publishing them needs the
MATCRO team's agreement.
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from matcro_point import source  # noqa: E402

PATHS = re.compile(r'([A-Za-z]:[\\/]+(Users|home)[\\/]|/home/[A-Za-z]|/Users/[A-Za-z]|\\\\[A-Za-z0-9_.-]+\\)')
EMAIL = re.compile(r'[\w.+-]+@[\w-]+\.[\w.-]+')
ALLOWED_EMAIL = ('git@github.com', 'noreply@anthropic.com', 'users.noreply.github.com', 'noreply.github.com')
ALLOWED_FORTRAN = {'matcro_point/fortran/diagnostics.f90'}
BINARY = ('.dll', '.so', '.dylib', '.lib', '.exp', '.pdb', '.obj', '.o', '.mod', '.nc', '.nc4',
          '.parquet', '.npz', '.npy', '.tif', '.tiff', '.exe')


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT)] + list(args), capture_output=True, text=True,
                          encoding='utf-8', errors='replace').stdout


def squash(text):
    return re.sub(r'\s+', '', text).upper()


def matcro_statements(src):
    statements = set()
    src = source.find_src(src)
    for path in src.iterdir():
        if path.suffix.lower() not in ('.f90', '.f', '.inc'):
            continue
        for line in source.normalized_text(path).splitlines():
            code = line.split('!', 1)[0] if not line.lstrip().startswith('!') else ''
            code = squash(code)
            if len(code) >= 25:
                statements.add(code)
    return statements


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--matcro-src', help='your MATCRO checkout, to detect copied statements')
    args = parser.parse_args()
    deny_file = ROOT / '.prepublish-deny.txt'
    deny = [w.strip() for w in deny_file.read_text(encoding='utf-8').splitlines()
            if w.strip() and not w.startswith('#')] if deny_file.is_file() else []
    statements = matcro_statements(args.matcro_src) if args.matcro_src else set()
    findings = []

    def scan(label, number, line):
        if PATHS.search(line):
            findings.append(('local path', label, number, line.strip()))
        for email in EMAIL.findall(line):
            if not email.endswith(ALLOWED_EMAIL):
                findings.append(('e-mail', label, number, email))
        for word in deny:
            if word.lower() in line.lower():
                findings.append(('deny-list word %r' % word, label, number, line.strip()))

    for name in git('ls-files').splitlines():
        path = ROOT / name
        if name.lower().endswith(BINARY):
            findings.append(('binary or data file', name, 0, ''))
            continue
        if name.lower().endswith(('.f90', '.f', '.inc')) and name not in ALLOWED_FORTRAN:
            findings.append(('Fortran file', name, 0, ''))
        if name == 'scripts/prepublish_check.py' or not path.is_file():
            continue
        try:
            lines = path.read_text(encoding='utf-8').splitlines()
        except UnicodeDecodeError:
            findings.append(('non-text file', name, 0, ''))
            continue
        for number, line in enumerate(lines, 1):
            scan(name, number, line)
            if statements:
                text = squash(line)
                if len(text) >= 25 and any(s in text for s in statements if len(s) <= len(text) + 2) or \
                        (len(text) >= 25 and text.strip("'\"(),") in statements):
                    findings.append(('MATCRO statement', name, number, line.strip()[:100]))
    for number, line in enumerate(git('log', '--format=%H %an <%ae>%n%B').splitlines(), 1):
        scan('commit messages', number, line)

    for kind, where, number, text in findings:
        print('%-22s %s:%s  %s' % (kind, where, number, text))
    print('%d finding(s)%s' % (len(findings), '' if statements else
                                '; MATCRO statements not checked (pass --matcro-src)'))
    return 1 if findings else 0


if __name__ == '__main__':
    sys.exit(main())
