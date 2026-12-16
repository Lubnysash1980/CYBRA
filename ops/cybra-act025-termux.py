#!/usr/bin/env python3
"""ACT-025 upgrade of existing local report and AutoStake hooks."""
import os, sys, fcntl, hashlib, re, subprocess, tempfile, stat, shlex
from pathlib import Path
from contextlib import ExitStack
REV='203eb65e83cf3a4602520ac6c3544a3b56ed7805'
FILES={
'ops/cybra-platform-status.py':'57d1c5fd4dada7fa15df3fd4b2c0279226dc6e5e',
'ops/cybra-report-export.py':'4ca3a05b00b3ab0c3e053f73dcffec330b89cf5a',
'ops/test_cybra_platform_status.py':'51f935df0ba44a753403d9de97030d93d1959487',
'ops/test_cybra_report_export.py':'60f96ecd71b88261b70c68aaafa69c5910030969',
'modules/stakeawtodump/bin/actions-auto.py':'72621d447ba20b6e579b1fb1bf20083b09397e3c'}
HOME=Path.home()
CONTROL=HOME/'.local/cybra-actions-control'
STATE=Path(os.environ.get('CYBRA_HUB_STATE',str(HOME/'.local/state/cybra-hub')))
MARK='# CYBRA_REPORT_EXPORT_V1'
def regular(p):
    if p.is_symlink() or not p.is_file() or p.stat().st_uid!=os.getuid():
        raise ValueError('unsafe or missing file: '+str(p))
    return p.read_bytes()
def private_dir(p):
    if not p.is_absolute() or p.is_symlink() or not p.is_dir() or p.stat().st_uid!=os.getuid() or p.stat().st_mode & 0o022:
        raise ValueError('unsafe or missing directory: '+str(p))
def blob(b):
    return hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()
def lock(stack,p):
    fd=os.open(p,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
    f=stack.enter_context(os.fdopen(fd,'rb+'))
    if not stat.S_ISREG(os.fstat(fd).st_mode) or os.fstat(fd).st_uid!=os.getuid():
        raise ValueError('unsafe lock: '+str(p))
    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
def update_wrapper(old,dest):
    lines=old.splitlines(keepends=True)
    reports=[i for i,l in enumerate(lines) if MARK in l]
    if len(reports)!=1: raise ValueError('expected one report hook')
    i=reports[0]
    pattern=r'^if python3 (\S+) >> (\S+) 2>&1; then :; else printf "CYBRA report exit=%s\\n" "\$\?" >> (\S+); fi # CYBRA_REPORT_EXPORT_V1\s*$'
    m=re.fullmatch(pattern,lines[i])
    log=str(CONTROL/'report-export.log')
    if not m or m[2]!=log or m[3]!=log or not m[1].endswith('/cybra-report-export.py'):
        raise ValueError('unrecognized report hook')
    lines[i]='if python3 '+shlex.quote(str(dest/'cybra-report-export.py'))+' >> '+shlex.quote(log)+' 2>&1; then :; else printf "CYBRA report exit=%s\\n" "$?" >> '+shlex.quote(log)+'; fi '+MARK+'\n'
    hits=[]
    token_re=r'(?<![\w/.-])(?:"[^"\n]*actions-auto\.py"|\'[^\'\n]*actions-auto\.py\'|[^\s;|&<>"\']*actions-auto\.py)(?=$|[\s;|&<>])'
    for j,line in enumerate(lines):
        if line.lstrip().startswith('#') or 'actions-auto.py' not in line: continue
        matches=list(re.finditer(token_re,line))
        if len(matches)!=1 or not re.search(r'\bpython3?\b',line): raise ValueError('unrecognized AutoStake hook')
        tok=matches[0]; val=tok.group().strip('"\'')
        for prefix in ('$'+'{HOME}/','$HOME/','~/'):
            if val.startswith(prefix): val=str(HOME)+'/'+val[len(prefix):]; break
        p=Path(val)
        if not p.is_absolute() or HOME.resolve() not in p.resolve().parents or p.is_symlink(): raise ValueError('unsafe AutoStake path')
        regular(p); hits.append((j,tok))
    if len(hits)!=1: raise ValueError('expected one AutoStake hook')
    j,tok=hits[0]
    lines[j]=lines[j][:tok.start()]+shlex.quote(str(dest/'actions-auto.py'))+lines[j][tok.end():]
    return ''.join(lines)
def run():
    os.umask(0o077)
    private_dir(CONTROL); private_dir(STATE)
    wrapper=CONTROL/'run.sh'; dest=CONTROL/('report-act025-'+REV[:12])
    with tempfile.TemporaryDirectory(prefix='.act025-',dir=CONTROL) as tmp:
        stage=Path(tmp); release=stage/'release'; release.mkdir(mode=0o700)
        for path,sha in FILES.items():
            p=release/Path(path).name
            print('Checking:',path,flush=True)
            subprocess.run(['curl','-fsSL','--max-time','90','--proto','=https','--proto-redir','=https','https://raw.githubusercontent.com/Lubnysash1980/CYBRA/'+REV+'/'+path,'-o',str(p)],check=True)
            b=p.read_bytes()
            if blob(b)!=sha: raise ValueError('Git blob mismatch: '+path)
            compile(b,str(p),'exec'); p.chmod(0o600)
        subprocess.run([sys.executable,'-B','-m','unittest','-v','test_cybra_platform_status','test_cybra_report_export'],cwd=release,check=True)
        if '--check' in sys.argv[1:]:
            print('ACT-025 tests PASS; no installation'); return
        with ExitStack() as stack:
            for p in (CONTROL/'report-install.lock',STATE/'watchdog.lock',STATE/'verification.lock'): lock(stack,p)
            if os.path.lexists(STATE/'hub-activation.pending'): raise ValueError('pending activation')
            old=regular(wrapper); new=update_wrapper(old.decode(),dest).encode()
            candidate=stage/'run.sh'; candidate.write_bytes(new)
            candidate.chmod(stat.S_IMODE(wrapper.stat().st_mode))
            subprocess.run(['bash','-n',str(candidate)],check=True)
            if os.path.lexists(dest):
                private_dir(dest)
                for path,sha in FILES.items():
                    if blob(regular(dest/Path(path).name))!=sha: raise ValueError('existing version mismatch')
            else: os.rename(release,dest)
            if new!=old:
                backup=CONTROL/('run.sh.act025-backup.'+stage.name.removeprefix('.act025-'))
                with backup.open('xb') as f: f.write(old); f.flush(); os.fsync(f.fileno())
                if regular(wrapper)!=old: raise ValueError('wrapper changed concurrently')
                os.replace(candidate,wrapper); print('Rollback copy:',backup)
            print('ACT-025 hooks installed:',dest)
    r=subprocess.run([sys.executable,str(dest/'cybra-platform-status.py'),'--state',str(STATE)])
    print('ACT-025 installation PASS; local status exit='+str(r.returncode))
if __name__=='__main__':
    try:
        if any(a!='--check' for a in sys.argv[1:]): raise ValueError('usage: python3 cybra-act025-termux.py [--check]')
        run()
    except BlockingIOError:
        print('ACT-025 BUSY; no hooks changed',file=sys.stderr); sys.exit(75)
    except (OSError,ValueError,subprocess.CalledProcessError) as e:
        print('ACT-025 BLOCKED:',e,file=sys.stderr); sys.exit(2)
