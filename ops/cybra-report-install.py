#!/usr/bin/env python3
"""Install pinned CYBRA report exporter without restarting PM2."""
import fcntl
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

REV = 'ef69c466015b8dc33f77f6eae0c2d50dc012b0ce'
FILES = {'cybra-platform-status.py': '9eccb8d6b19e0147c617550fb84d948faa3045ec',
         'cybra-report-export.py': '4ca3a05b00b3ab0c3e053f73dcffec330b89cf5a'}
MARKER = '# CYBRA_REPORT_EXPORT_V1'


def wrapper_text(text, exporter, log):
    if text.count(MARKER) > 1:
        raise ValueError('duplicate export marker')
    block = ('if python3 ' + shlex.quote(str(exporter)) + ' >> ' + shlex.quote(str(log)) + ' 2>&1; then :; '
             'else printf "CYBRA report exit=%s\\n" "$?" >> ' + shlex.quote(str(log)) + '; fi ' + MARKER + '\n')
    if MARKER in text:
        if block.strip() not in text.splitlines():
            raise ValueError('unexpected existing export hook')
        return text
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        if line.rstrip().endswith('# CYBRA_HUB_STAGE'):
            lines.insert(i, block)
            return ''.join(lines)
    return text.rstrip('\n') + '\n' + block


def install(control):
    os.umask(0o077)
    if control.is_symlink() or not control.is_dir():
        raise ValueError('invalid control directory')
    wrapper = control / 'run.sh'
    if wrapper.is_symlink() or not wrapper.is_file():
        raise ValueError('missing or unsafe run.sh')
    with (control / 'report-install.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        dest = control / ('report-' + REV[:12])
        stage = Path(tempfile.mkdtemp(prefix='.report-install.', dir=control))
        try:
            for name, expected in FILES.items():
                p = stage / name
                subprocess.run(['curl', '-fsSL', '--max-time', '60', '--proto', '=https', 'https://raw.githubusercontent.com/Lubnysash1980/CYBRA/' + REV + '/ops/' + name, '-o', str(p)], check=True)
                actual = subprocess.check_output(['git', 'hash-object', str(p)], text=True).strip()
                if actual != expected:
                    raise ValueError('blob mismatch: ' + name)
                compile(p.read_bytes(), name, 'exec')
            if dest.exists() or dest.is_symlink():
                if dest.is_symlink() or not dest.is_dir() or any((dest/n).is_symlink() or not (dest/n).is_file() or (dest/n).read_bytes() != (stage/n).read_bytes() for n in FILES):
                    raise ValueError('existing report version differs')
            else:
                release = stage / 'release'
                release.mkdir(mode=0o700)
                for n in FILES:
                    (stage/n).rename(release/n)
                release.rename(dest)
            old = wrapper.read_text(encoding='utf-8')
            new = wrapper_text(old, dest/'cybra-report-export.py', control/'report-export.log')
            if new != old:
                candidate = stage/'run.sh'
                candidate.write_text(new, encoding='utf-8')
                candidate.chmod(wrapper.stat().st_mode & 0o777)
                subprocess.run(['bash', '-n', str(candidate)], check=True)
                backup = stage/'previous-run.sh'
                shutil.copy2(wrapper, backup)
                backup.chmod(0o600)
                backup.rename(control/('run.sh.report-backup.' + stage.name.split('.')[-1]))
                if wrapper.read_text(encoding='utf-8') != old:
                    raise ValueError('run.sh changed concurrently')
                os.replace(candidate, wrapper)
            print('CYBRA report hook installed: ' + str(dest))
        finally:
            shutil.rmtree(stage)


if __name__ == '__main__':
    install(Path.home()/'.local/cybra-actions-control')
