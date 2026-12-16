#!/usr/bin/env python3
"""CYBRA encrypted backup controller. One writer per vault; offline recovery only."""
import argparse, contextlib, fcntl, hashlib, importlib.util, json, multiprocessing, os, re, shutil, signal, stat, struct, tempfile, threading, time, uuid
from pathlib import Path
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives import hashes
from cryptography.exceptions import InvalidTag

BASE=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('autopack',BASE/'cybra-autopack.py')
a=importlib.util.module_from_spec(spec);spec.loader.exec_module(a)
dspec=importlib.util.spec_from_file_location('discovery',BASE/'cybra_discovery.py')
d=importlib.util.module_from_spec(dspec);dspec.loader.exec_module(d)
HOME=Path.home(); DEFAULT=HOME/'.local/state/cybra-save-restore'
ID=re.compile(r'[a-f0-9]{32}\Z'); NAME=re.compile(r'[A-Za-z0-9_-]{1,40}\Z'); CHUNK=4*1024*1024
DELAYS=(5,10,20); PERIOD=7200; MAX_AGE=10800

def need(ok,msg):
    if not ok: raise ValueError(msg)
def atomic(p,data):
    fd,n=tempfile.mkstemp(prefix='.write-',dir=p.parent)
    try:
        with os.fdopen(fd,'wb') as f: f.write(data);f.flush();os.fsync(f.fileno())
        os.replace(n,p)
        # Some removable filesystems do not support directory fsync.
        try:
            d=os.open(p.parent,os.O_RDONLY);os.fsync(d);os.close(d)
        except OSError: pass
    finally: Path(n).unlink(missing_ok=True)
def key_at(state,create=False):
    p=state/'key.bin'
    if create and not p.exists():
        try:
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f: f.write(os.urandom(32));f.flush();os.fsync(f.fileno())
        except FileExistsError: pass
    s=p.lstat();need(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and not s.st_mode&0o077,'key must be private regular file')
    k=p.read_bytes();need(len(k)==32,'invalid key');return k

def cipher(key,domain):
    return AESGCM(HKDF(algorithm=hashes.SHA256(),length=32,salt=None,info=b'CYBRA-v2/'+domain).derive(key))
def seal(key,domain,obj):
    nonce=os.urandom(12);return nonce+cipher(key,domain).encrypt(nonce,json.dumps(obj,sort_keys=True).encode(),domain)
def unseal(key,domain,data):
    need(len(data)>=28,'invalid encrypted record');return json.loads(cipher(key,domain).decrypt(data[:12],data[12:],domain))
def put(p,k,d,obj): atomic(p,seal(k,d,obj))
def get(p,k,d):
    need(p.is_file() and not p.is_symlink() and p.stat().st_size<=16*1024*1024,'invalid encrypted record file');return unseal(k,d,p.read_bytes())

def enc_file(src,dst,k,g,idx):
    domain=b'file/'+g.encode()+b'/'+str(idx).encode(); c=cipher(k,domain); total=0; seq=0
    with src.open('rb') as inp,dst.open('xb') as out:
        while True:
            data=inp.read(CHUNK)
            if not data: break
            nonce=os.urandom(12); aad=domain+struct.pack('>Q',seq);blob=c.encrypt(nonce,data,aad)
            out.write(struct.pack('>I',len(blob))+nonce+blob);total+=len(data);seq+=1
        out.flush();os.fsync(out.fileno())
    return total

def dec_file(src,dst,k,g,idx,size):
    domain=b'file/'+g.encode()+b'/'+str(idx).encode();c=cipher(k,domain);total=0;seq=0
    need(src.is_file() and not src.is_symlink(),'missing ciphertext')
    with src.open('rb') as inp, (dst.open('xb') if dst else contextlib.nullcontext(None)) as out:
        while total<size:
            header=inp.read(4);need(len(header)==4,'truncated ciphertext');n=struct.unpack('>I',header)[0]
            need(16<n<=CHUNK+16 and n-16<=size-total,'invalid chunk length')
            nonce=inp.read(12);blob=inp.read(n);need(len(nonce)==12 and len(blob)==n,'truncated chunk')
            data=c.decrypt(nonce,blob,domain+struct.pack('>Q',seq));total+=len(data);seq+=1
            if out:out.write(data)
        need(not inp.read(1),'unexpected trailing ciphertext')
    need(total==size,'size mismatch')

def vault(path):
    need(path.is_dir() and not path.is_symlink(),'media unavailable')
    return path

def media_id(path,k,create=False):
    vault(path);marker=path/'VAULT.enc'
    if not marker.exists() and create:
        need(not any(path.iterdir()),'new vault must be empty');put(marker,k,b'vault',{'id':uuid.uuid4().hex})
    ident=get(marker,k,b'vault')['id'];need(isinstance(ident,str) and ID.fullmatch(ident),'invalid vault identity');return ident

def publish(path,snap,k,origin=None,created=None):
    ident=media_id(path,k);meta=a.load(snap);g=uuid.uuid4().hex;stage=Path(tempfile.mkdtemp(prefix='.pending-',dir=path));files=[]
    try:
        for i,p in enumerate(sorted(snap.iterdir())):
            need(p.is_file() and not p.is_symlink(),'unsafe source')
            size=enc_file(p,stage/('%06d.bin'%i),k,g,i);files.append({'name':p.name,'size':size})
        index={'schema':1,'id':g,'created':created or time.time(),'published':time.time(),'repositories':len(meta['repositories']),'files':files,'origin':origin}
        put(stage/'index.enc',k,b'index/'+g.encode(),index)
        # Verify authenticated content before changing the selected generation.
        verify_generation(stage,k,g)
        need(media_id(path,k)==ident,'media identity changed');final=path/g;stage.rename(final)
        put(path/'RESTORE.enc',k,b'pointer',{'id':g,'created':index['created']})
        return index
    finally:
        if stage.exists():shutil.rmtree(stage)

def verify_generation(folder,k,g,out=None):
    need(ID.fullmatch(g) and folder.is_dir() and not folder.is_symlink(),'invalid generation')
    index=get(folder/'index.enc',k,b'index/'+g.encode());need(index.get('id')==g and index.get('schema')==1,'wrong generation')
    files=index['files'];need(isinstance(files,list) and 0<len(files)<100000,'invalid index')
    names=set();expected={'index.enc'}
    if out:out.mkdir(mode=0o700)
    for i,row in enumerate(files):
        name=row['name'];size=row['size'];need(isinstance(name,str) and a.SAFE.fullmatch(name) and name not in ('.','..') and name not in names and type(size)==int and size>=0,'unsafe index entry')
        names.add(name);part='%06d.bin'%i;expected.add(part)
        dec_file(folder/part,out/name if out else None,k,g,i,size)
    need({p.name for p in folder.iterdir()}==expected,'unexpected encrypted files')
    if out:a.load(out)
    return index

def current(path,k):
    p=get(vault(path)/'RESTORE.enc',k,b'pointer');g=p['id'];need(isinstance(g,str) and ID.fullmatch(g),'invalid pointer');return g

def candidates(path,k):
    # Use authenticated creation time, not filenames or filesystem timestamps.
    result=[]
    for p in vault(path).iterdir():
        if ID.fullmatch(p.name) and p.is_dir() and not p.is_symlink():
            try:
                i=get(p/'index.enc',k,b'index/'+p.name.encode());need(i['id']==p.name,'wrong index');result.append((float(i['created']),p.name))
            except (OSError,ValueError,KeyError,TypeError,InvalidTag):continue
    return sorted(result,reverse=True)

def failure(e):
    s=str(e).lower()
    if isinstance(e,InvalidTag):return 'AUTH_TAG_INVALID'
    if isinstance(e,FileNotFoundError):return 'MISSING_FILE_OR_MEDIA'
    if isinstance(e,PermissionError):return 'ACCESS_DENIED'
    if isinstance(e,OSError) and e.errno==28:return 'DISK_FULL'
    for reason in ('AUTH_FAILED','NETWORK_INTERRUPTED','DISK_FULL','OBJECT_CORRUPTION','GIT_TIMEOUT'):
        if reason.lower() in s:return reason
    if 'git fetch' in s or 'git ls-remote' in s:return 'GIT_FETCH_FAILED'
    if 'git fsck' in s:return 'GIT_OBJECT_INTEGRITY_FAILED'
    if 'checksum' in s:return 'CHECKSUM_FAILED'
    if 'ref mismatch' in s or 'head mismatch' in s:return 'GIT_REF_MISMATCH'
    if 'media unavailable' in s:return 'MEDIA_UNAVAILABLE'
    return 'VALIDATION_FAILED' if isinstance(e,(ValueError,KeyError,TypeError)) else type(e).__name__

def audit(path,k):
    media_id(path,k);g=current(path,k);return verify_generation(path/g,k,g)

def recover(path,peers,k,scratch,emit):
    choices=[]
    for p in [path]+peers:
        try:choices.extend((created,str(p),g) for created,g in candidates(p,k))
        except (OSError,ValueError):continue
    for _,where,g in sorted(choices,reverse=True):
        source=Path(where);plain=scratch/('recover-'+uuid.uuid4().hex)
        try:
            index=verify_generation(source/g,k,g,plain)
            # Validate all repositories before republishing. Each archive restored independently.
            check=scratch/('check-'+uuid.uuid4().hex);check.mkdir()
            try:
                for row in a.load(plain)['repositories']:
                    a.extract(plain,row,check/row['archive'])
            finally:shutil.rmtree(check)
            if source==path:
                put(path/'RESTORE.enc',k,b'pointer',{'id':g,'created':index['created']});result=index
            else:result=publish(path,plain,k,origin=g,created=index['created'])
            emit('RECOVERED_VERIFIED',{'generation':result['id'],'source_generation':g});return result
        except (OSError,RuntimeError,ValueError,KeyError,TypeError,InvalidTag) as e:emit('RECOVERY_CANDIDATE_REJECTED',{'generation':g,'reason':failure(e)})
        finally:
            if plain.exists():shutil.rmtree(plain)
    return None

def private_state(p):
    p.mkdir(mode=0o700,parents=True,exist_ok=True);s=p.lstat();need(stat.S_ISDIR(s.st_mode) and s.st_uid==os.getuid() and not s.st_mode&0o077,'controller state must be private');return p

def config(state,k):return get(state/'config.enc',k,b'config')
def save_config(state,k,c):put(state/'config.enc',k,b'config',c)
def statefile(state,k):
    return get(state/'status.enc',k,b'status') if (state/'status.enc').exists() else {}
def store_status(state,k,s):put(state/'status.enc',k,b'status',s)
def event(state,k,rid,kind,data):
    folder=state/'events';folder.mkdir(mode=0o700,exist_ok=True)
    put(folder/(rid+'-'+kind+'-'+uuid.uuid4().hex+'.enc'),k,b'event',{'request_id':rid,'kind':kind,'pid':os.getpid(),'time':time.time(),**data})

def identity():
    try:boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    except OSError:boot='unknown'
    try:start=Path('/proc/self/stat').read_text().rsplit(')',1)[1].split()[19]
    except (OSError,IndexError):start='unknown'
    return {'pid':os.getpid(),'boot':boot,'start_ticks':start}

def worker(state,k,slot,peers,roots,local_only,remotes,rid,delays=DELAYS):
    request=get(state/(rid+'.request.enc'),k,b'request');need(request['request_id']==rid and request['slot']==slot['name'] and request['operation']=='AUDIT_REPAIR_UPDATE','request mismatch')
    stop=threading.Event();beat=state/'heartbeat.enc'
    def heartbeat():
        while not stop.is_set():
            put(beat,k,b'heartbeat',{'request_id':rid,'slot':slot['name'],'time':time.time(),**identity()});stop.wait(5)
    th=threading.Thread(target=heartbeat,daemon=True);th.start()
    emit=lambda kind,data:event(state,k,rid,kind,{'slot':slot['name'],**data})
    p=Path(slot['path']);result={'status':'FAILED','reason':'UNKNOWN','next_due':time.time()+slot['period']}
    try:
        need(media_id(p,k)==slot['vault_id'],'media identity mismatch')
        with tempfile.TemporaryDirectory(prefix='work-',dir=state) as tmp:
            work=Path(tmp);old=None;repaired=False
            if (p/'RESTORE.enc').exists() or any(ID.fullmatch(q.name) for q in p.iterdir()):
                try:old=audit(p,k);emit('AUDIT_PASS',{'generation':old['id']})
                except (OSError,ValueError,KeyError,TypeError,InvalidTag) as e:
                    emit('AUDIT_FAIL',{'reason':failure(e)})
                    # Other vaults are read only; repair only the affected vault.
                    for delay in delays:
                        time.sleep(delay);old=recover(p,peers,k,work,emit)
                        if old:repaired=True;break
                    if old is None:emit('NO_VALID_RECOVERY',{})
            elif peers:
                old=recover(p,peers,k,work,emit);repaired=bool(old)
            for attempt,delay in enumerate((0,)+tuple(delays),1):
                if delay:time.sleep(delay)
                stage=work/('attempt-'+str(attempt));stage.mkdir();store=stage/'store';store.mkdir();(store/'snapshots').mkdir()
                try:
                    if old:
                        prev=store/'snapshots'/'git-prior';verify_generation(p/old['id'],k,old['id'],prev)
                        a.atom_json(store/'RESTORE.json',{'snapshot':'git-prior','manifest_sha256':a.b.checksum(prev/'manifest.json')})
                    if remotes is not None:a.atom_json(store/'remotes.json',remotes)
                    # All scratch, including AutoPack's Git temporary mirrors, stays private.
                    prior=tempfile.tempdir;tempfile.tempdir=str(stage)
                    try:
                        with open(os.devnull,'w') as sink,contextlib.redirect_stdout(sink):a.update(store,[Path(x) for x in roots],local_only,exclude=[state,p,*peers])
                    finally:tempfile.tempdir=prior
                    snap=a.selected(store);index=publish(p,snap,k)
                    result={'status':'HEALTHY','generation':index['id'],'repositories':index['repositories'],'created':index['created'],'reason':None,'next_due':time.time()+slot['period']};break
                except (OSError,RuntimeError,ValueError,KeyError,TypeError,InvalidTag) as e:
                    reason=failure(e);emit('UPDATE_FAILED',{'attempt':attempt,'reason':reason})
                    result={'status':('RECOVERED' if repaired else 'UPDATE_DEFERRED') if old else 'FAILED','reason':reason,'next_due':time.time()+slot['period']}
                    if old:result.update(generation=old['id'],repositories=old['repositories'],created=old['created'])
                finally:shutil.rmtree(stage)
            if result['status']=='FAILED' and not old:
                old=recover(p,peers,k,work,emit)
                if old:result.update(status='RECOVERED',generation=old['id'],repositories=old['repositories'],created=old['created'])
    except (OSError,RuntimeError,ValueError,KeyError,TypeError,InvalidTag) as e:result['reason']=failure(e)
    finally:
        stop.set();th.join();result.update(worker_pid=os.getpid(),finished=time.time(),request_id=rid)
        put(state/(rid+'.response.enc'),k,b'response',result);emit('RESPONSE',result)

def discover_locked(state,k,c,extra=()):
    # Extra directories are explicit, persistent search roots, not new vaults.
    configured=list(c.get('discovery_roots',[]))
    for root in extra:
        root=root.expanduser().resolve(strict=True)
        need(root.is_dir() and root!=Path('/'),'invalid discovery root')
        if str(root) not in configured:configured.append(str(root))
    c['discovery_roots']=configured
    roots=d.roots(HOME,configured)
    rows=d.discover(c,state,k,media_id,roots)
    if extra or any(r['previous_path'] for r in rows):save_config(state,k,c)
    for row in rows:
        if row['previous_path']:event(state,k,uuid.uuid4().hex,'MEDIA_RELOCATED',row)
    report={'time':time.time(),'roots':[{'path':str(p),**d.probe(p)} for p in roots],'slots':rows}
    put(state/'discovery.enc',k,b'discovery',report)
    return report

def tick(state,k,force=None,delays=DELAYS):
    with (state/'controller.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:print('CONTROLLER_BUSY');return 75
        c=config(state,k);s=statefile(state,k);now=time.time()
        if force:need(any(x['name']==force for x in c['slots']),'unknown slot')
        # A RUNNING record with the exclusive controller lock now held is an interrupted cycle.
        for name,r in list(s.items()):
            if r.get('status')=='RUNNING':
                try:
                    response=get(state/(r['request_id']+'.response.enc'),k,b'response');need(response['request_id']==r['request_id'],'response mismatch');s[name]=response
                except (OSError,ValueError,KeyError,InvalidTag):s[name]={**r,'status':'INTERRUPTED','reason':'PREVIOUS_CONTROLLER_INTERRUPTED','next_due':now}
        store_status(state,k,s)
        media=discover_locked(state,k,c);ready={r['slot'] for r in media['slots'] if r['ready']};peers={r['slot'] for r in media['slots'] if r['identity_ok']}
        due=[x for x in c['slots'] if (force==x['name'] if force else now>=s.get(x['name'],{}).get('next_due',x['first_due']))]
        due=[x for x in due if x['name'] in ready]
        if force and force not in ready:print('MEDIA_UNAVAILABLE='+force);return 2
        if not due:print('NO_AVAILABLE_SLOT_DUE');return 0
        # No worker holds this lock: remove only abandoned private plaintext scratch.
        for scratch in state.glob('work-*'):
            if scratch.is_dir() and not scratch.is_symlink():shutil.rmtree(scratch)
        slot=min(due,key=lambda x:s.get(x['name'],{}).get('next_due',x['first_due']));rid=uuid.uuid4().hex
        request={'slot':slot['name'],'request_id':rid,'operation':'AUDIT_REPAIR_UPDATE','controller':identity(),'time':now}
        put(state/(rid+'.request.enc'),k,b'request',request);event(state,k,rid,'REQUEST',request)
        previous=s.get(slot['name'],{});s[slot['name']]={**previous,'status':'RUNNING','request_id':rid,'next_due':now+slot['period']};store_status(state,k,s)
        # On Linux/Termux fork inherits the locked FD. A second controller cannot overlap.
        process=multiprocessing.get_context('fork').Process(target=worker,args=(state,k,slot,[Path(x['path']) for x in c['slots'] if x!=slot and x['name'] in peers],c['roots'],c['local_only'],c.get('remotes'),rid,delays))
        process.start();process.join()
        try:response=get(state/(rid+'.response.enc'),k,b'response');need(response['request_id']==rid,'response mismatch')
        except (OSError,ValueError,KeyError,InvalidTag):response={'status':'INTERRUPTED','reason':'WORKER_EXIT_'+str(process.exitcode),'next_due':time.time()+slot['period'],'worker_pid':process.pid,'request_id':rid}
        s[slot['name']]=response;store_status(state,k,s);print(slot['name']+': '+response['status']);return 0 if response['status']=='HEALTHY' else 2

def restore_selected(path,k,dest,state,delays=DELAYS,repo=None):
    need(not dest.exists() and not dest.is_symlink(),'restore destination must be new')
    need(state!=dest and state not in dest.parents and path!=dest and path not in dest.parents and dest not in path.parents,'restore outside controller state and vault')
    media_id(path,k);ids=[]
    try:ids.append(current(path,k))
    except (OSError,ValueError,KeyError,InvalidTag):pass
    ids.extend(g for _,g in candidates(path,k) if g not in ids)
    dest.parent.mkdir(parents=True,exist_ok=True)
    for g in ids:
        with tempfile.TemporaryDirectory(prefix='restore-',dir=state) as tmp:
            snap=Path(tmp)/'snapshot';stage=Path(tempfile.mkdtemp(prefix='.restore-',dir=dest.parent))
            try:
                verify_generation(path/g,k,g,snap);m=a.load(snap)
                rows=[r for r in m['repositories'] if repo is None or r['archive']==repo or r['name']==repo]
                need(rows,'repository not found in generation')
                for row in rows:
                    target=stage/row['archive']
                    for i,delay in enumerate((0,)+tuple(delays)):
                        if delay:time.sleep(delay)
                        try:a.extract(snap,row,target);break
                        except (OSError,ValueError,RuntimeError):
                            if target.exists():shutil.rmtree(target)
                            if i==len(delays):raise
                    print('RESTORED='+row['archive'],flush=True)
                a.atom_json(stage/'RESTORED.json',{**m,'repositories':rows,'generation':g});need(not dest.exists(),'restore destination appeared');stage.rename(dest);print('RESTORE_OK='+g);return
            except (OSError,ValueError,RuntimeError,KeyError,TypeError,InvalidTag) as e:print('RESTORE_CANDIDATE_REJECTED='+failure(e))
            finally:
                if stage.exists():shutil.rmtree(stage)
    raise ValueError('no valid recovery generation')

def main():
    os.umask(0o077);p=argparse.ArgumentParser(description=__doc__);p.add_argument('--state',type=Path,default=DEFAULT);sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('init');q.add_argument('--root',type=Path,action='append',default=[]);q.add_argument('--local-only',action='store_true');q.add_argument('--remotes',type=Path)
    q=sub.add_parser('add');q.add_argument('name');q.add_argument('path',type=Path);q.add_argument('--hours',type=float,default=2)
    q=sub.add_parser('move');q.add_argument('name');q.add_argument('path',type=Path)
    q=sub.add_parser('discover');q.add_argument('--root',type=Path,action='append',default=[])
    q=sub.add_parser('tick');q.add_argument('--slot');sub.add_parser('run');sub.add_parser('status');q=sub.add_parser('debug');q.add_argument('--last',type=int,default=20)
    q=sub.add_parser('verify');q.add_argument('path',type=Path);q.add_argument('--all',action='store_true')
    q=sub.add_parser('restore');q.add_argument('path',type=Path);q.add_argument('--to',type=Path,required=True);q.add_argument('--repo')
    q=sub.add_parser('export-key');q.add_argument('path',type=Path)
    q=sub.add_parser('import-key');q.add_argument('path',type=Path)
    x=p.parse_args();state=private_state(x.state.expanduser().resolve())
    if x.cmd=='import-key':
        data=x.path.read_bytes();need(len(data)==32,'invalid key');fd=os.open(state/'key.bin',os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
        print('KEY_IMPORTED');return 0
    k=key_at(state,x.cmd=='init')
    if x.cmd=='init':
        need(not (state/'config.enc').exists(),'already initialized');c={'slots':[],'roots':[str(y.resolve(strict=True)) for y in x.root],'local_only':x.local_only,'remotes':a.catalog(x.remotes) if x.remotes else None};save_config(state,k,c);print('CONTROLLER_INITIALIZED')
    elif x.cmd=='add':
        need(NAME.fullmatch(x.name) and 2<=x.hours<=3,'invalid slot or interval');path=x.path.expanduser().resolve(strict=True);vault(path)
        with (state/'controller.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);c=config(state,k)
            need(all(x.name!=s['name'] and path!=Path(s['path']) and path not in Path(s['path']).parents and Path(s['path']) not in path.parents for s in c['slots']),'duplicate or nested vault')
            need(state!=path and state not in path.parents and path not in state.parents,'vault must be outside controller state');ident=media_id(path,k,True);need(all(ident!=s['vault_id'] for s in c['slots']),'duplicate vault identity');
            if any(Path(s['path']).exists() and Path(s['path']).stat().st_dev==path.stat().st_dev for s in c['slots']):print('WARNING: same filesystem; not independent physical media')
            c['slots'].append({'name':x.name,'path':str(path),'vault_id':ident,'period':int(x.hours*3600),'first_due':time.time()+len(c['slots'])*300});save_config(state,k,c);print('SLOT_ADDED='+x.name)
    elif x.cmd=='move':
        with (state/'controller.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);c=config(state,k);slot=next((v for v in c['slots'] if v['name']==x.name),None);need(slot is not None,'unknown slot');path=x.path.expanduser().resolve(strict=True);need(media_id(path,k)==slot['vault_id'],'media identity mismatch');need(all(path!=Path(v['path']) and path not in Path(v['path']).parents and Path(v['path']) not in path.parents for v in c['slots'] if v!=slot),'duplicate or nested vault');need(state!=path and state not in path.parents and path not in state.parents,'vault must be outside controller state');slot['path']=str(path);save_config(state,k,c);print('SLOT_MOVED='+x.name)
    elif x.cmd=='discover':
        with (state/'controller.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);print(json.dumps(discover_locked(state,k,config(state,k),x.root),indent=2))
    elif x.cmd=='tick':return tick(state,k,x.slot)
    elif x.cmd=='run':
        while True:tick(state,k);time.sleep(60)
    elif x.cmd=='status':
        c=config(state,k);s=statefile(state,k);now=time.time();rows=[]
        for slot in c['slots']:
            r=dict(s.get(slot['name'],{'status':'NOT_RUN'}));r['slot']=slot['name'];r['media_available']=Path(slot['path']).is_dir();r['stale']=now-r.get('created',0)>MAX_AGE
            try:
                path=Path(slot['path']);r['media_identity_ok']=media_id(path,k)==slot['vault_id'];r['generations_present']=sum(bool(ID.fullmatch(v.name) and v.is_dir() and not v.is_symlink()) for v in path.iterdir()) if r['media_identity_ok'] else None
            except (OSError,ValueError,KeyError,InvalidTag):r['media_identity_ok']=False;r['generations_present']=None
            rows.append(r)
        hb=None
        if (state/'heartbeat.enc').exists():
            try:hb=get(state/'heartbeat.enc',k,b'heartbeat');hb['stale']=now-hb['time']>15
            except (OSError,ValueError,InvalidTag):hb={'status':'INVALID_HEARTBEAT'}
        discovery=None
        if (state/'discovery.enc').exists():
            try:discovery=get(state/'discovery.enc',k,b'discovery')
            except (OSError,ValueError,InvalidTag):discovery={'status':'INVALID_DISCOVERY'}
        print(json.dumps({'slots':rows,'count':len(rows),'heartbeat':hb,'last_discovery':discovery},indent=2))
    elif x.cmd=='debug':
        folder=state/'events';rows=[]
        for f in sorted(folder.glob('*.enc'),key=lambda f:f.stat().st_mtime_ns)[-max(1,min(x.last,200)):]:
            try:rows.append(get(f,k,b'event'))
            except (OSError,ValueError,InvalidTag):rows.append({'kind':'EVENT_DAMAGED'})
        print(json.dumps(rows,indent=2))
    elif x.cmd=='verify':
        path=x.path.resolve(strict=True);media_id(path,k)
        if x.all:
            results=[]
            for folder in sorted(path.iterdir()):
                if not ID.fullmatch(folder.name):continue
                try:
                    info=verify_generation(folder,k,folder.name);results.append({'id':folder.name,'status':'HEALTHY',**{f:info[f] for f in ('created','repositories')}})
                except (OSError,ValueError,KeyError,TypeError,InvalidTag) as e:results.append({'id':folder.name,'status':'CORRUPT_OR_UNREADABLE','reason':failure(e)})
            print(json.dumps(results,indent=2));return 0 if results and all(r['status']=='HEALTHY' for r in results) else 2
        else:
            info=audit(path,k);print(json.dumps({f:info[f] for f in ('id','created','repositories')},indent=2))
    elif x.cmd=='restore':
        with (state/'controller.lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB);restore_selected(x.path.resolve(strict=True),k,x.to.expanduser().resolve(),state,repo=x.repo)
    elif x.cmd=='export-key':
        fd=os.open(x.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'wb') as f:f.write(k);f.flush();os.fsync(f.fileno())
        print('KEY_EXPORTED_SEPARATELY')
    return 0

if __name__=='__main__':
    try:raise SystemExit(main())
    except (OSError,RuntimeError,ValueError,KeyError,TypeError,InvalidTag) as e:print('CONTROLLER_BLOCKED='+failure(e));raise SystemExit(2)
