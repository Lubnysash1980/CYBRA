#!/usr/bin/env python3
"""Portable, versioned CYBRA Git mirrors. Run with Python 3.8+ and Git."""
import argparse, datetime, fcntl, importlib.util, json, os, re, shutil
import sys, tarfile, tempfile, uuid
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

BASE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('backup', BASE/'cybra-git-backup.py')
b = importlib.util.module_from_spec(spec)
spec.loader.exec_module(b)
DEFAULTS = {name: 'https://github.com/Lubnysash1980/'+name+'.git'
            for name in ('CYBRA','cybra-node','cybra-ads')}
SAFE = re.compile(r'[A-Za-z0-9_.-]+\Z')


def require(ok, msg):
    if not ok: raise ValueError(msg)


def atom_json(path, value):
    fd, name = tempfile.mkstemp(prefix='.new-', dir=path.parent)
    try:
        with os.fdopen(fd,'w') as f:
            json.dump(value,f,indent=2,sort_keys=True); f.write('\n'); f.flush(); os.fsync(f.fileno())
        os.replace(name,path)
    finally: Path(name).unlink(missing_ok=True)


def catalog(path):
    if not path.exists(): return DEFAULTS
    data = json.loads(path.read_text())
    require(isinstance(data,dict) and data,'invalid remote catalog')
    for name,url in data.items():
        require(isinstance(name,str) and SAFE.fullmatch(name) and name not in ('.','..'), 'invalid remote name')
        require(isinstance(url,str),'invalid remote URL')
        u=urlsplit(url)
        require((u.scheme=='https' and u.hostname and not u.username and not u.password and not u.query and not u.fragment) or
                (u.scheme=='ssh' and u.hostname and not u.password and not u.query and not u.fragment) or
                re.fullmatch(r'[\w.-]+@[\w.-]+:[\w./-]+',url) or (Path(url).is_absolute() and Path(url).is_dir()), 'unsafe remote URL; no embedded credentials')
    return data


def load(snap):
    b.verify(snap)
    m=json.loads((snap/'manifest.json').read_text())
    require(m.get('schema')==2 and isinstance(m.get('repositories'),list),'unsupported snapshot')
    names=set(); parts=set()
    for row in m['repositories']:
        name=row['archive']; pp=row['parts']
        require(SAFE.fullmatch(name) and name.endswith('.git') and name not in names,'unsafe archive name')
        names.add(name)
        require(isinstance(pp,list) and pp and all(isinstance(p,str) and SAFE.fullmatch(p) and p.startswith(name[:-4]+'.tar.gz.part-') and p not in parts for p in pp),'invalid archive parts')
        require(len(set(pp))==len(pp) and pp==sorted(pp),'invalid part order')
        parts.update(pp)
        require(isinstance(row['ref_map'],dict),'missing ref map')
    require(parts=={p.name for p in snap.iterdir()}-{'manifest.json','SHA256SUMS'},'unlisted parts')
    return m


def selected(store):
    p=store/'RESTORE.json'
    if not p.exists(): return None
    data=json.loads(p.read_text()); name=data['snapshot']
    require(isinstance(name,str) and re.fullmatch(r'git-[A-Za-z0-9-]+',name),'invalid snapshot pointer')
    snap=store/'snapshots'/name
    require(snap.is_dir() and not snap.is_symlink(),'missing snapshot')
    require(b.checksum(snap/'manifest.json')==data['manifest_sha256'],'manifest pointer mismatch')
    return snap


class PartReader:
    def __init__(self, paths):
        self.paths=iter(paths); self.file=None
    def read(self,size):
        blocks=[]
        while size:
            if self.file is None:
                path=next(self.paths,None)
                if path is None: break
                self.file=path.open('rb')
            data=self.file.read(size)
            if data: blocks.append(data); size-=len(data)
            else: self.close()
        return b''.join(blocks)
    def close(self):
        if self.file is not None: self.file.close(); self.file=None


def extract(snap,row,dest):
    """Never extract links, hooks, or config from the archive. Rebuild bare config."""
    dest.mkdir(mode=0o700)
    prefix=row['archive']; seen=set()
    # Stream across FAT32-sized parts without constructing a large temporary archive.
    stream=PartReader(snap/p for p in row['parts'])
    try:
        with tarfile.open(fileobj=stream,mode='r|gz') as tar:
            for member in tar:
                raw=member.name; path=PurePosixPath(raw)
                require(not path.is_absolute() and '..' not in path.parts and path.parts and path.parts[0]==prefix,'unsafe tar path')
                require(member.isdir() or member.isfile(),'unsafe tar member type')
                rel=path.parts[1:]
                require(tuple(rel) not in seen,'duplicate archive member'); seen.add(tuple(rel))
                if not rel: require(member.isdir(),'invalid archive root'); continue
                top=rel[0]
                require(top in ('HEAD','config','description','packed-refs','shallow','refs','objects','info') and (top in ('refs','objects','info') or len(rel)==1),'unexpected Git member')
                # Do not trust configuration, alternate object paths, grafts or hooks.
                if top in ('config','description','info'):
                    continue
                require(not (top=='objects' and len(rel)>1 and rel[1]=='info' and len(rel)>2),'external object metadata prohibited')
                out=dest.joinpath(*rel)
                if member.isdir(): out.mkdir(parents=True,exist_ok=True)
                else:
                    out.parent.mkdir(parents=True,exist_ok=True)
                    with tar.extractfile(member) as inp,out.open('xb') as f: shutil.copyfileobj(inp,f,1024*1024)
    finally: stream.close()
    (dest/'config').write_text('[core]\n\trepositoryformatversion = 0\n\tbare = true\n\tfilemode = true\n')
    require(b.git(dest,'rev-parse','--is-bare-repository')=='true','not a bare Git mirror')
    b.git(dest,'fsck','--full','--no-reflogs')
    require(list(b.head(dest))==[row['head'],row['head_ref']],'HEAD mismatch')
    actual={n:list(v) for n,v in b.refs(dest).items()}
    require(actual==row['ref_map'],'ref mismatch')
    require((b.git(dest,'rev-parse','--is-shallow-repository')=='true')==row['shallow'],'shallow mismatch')


def remote_snapshot(name,url,stage,work,i,old,previous):
    mirror=work/('remote-'+name+'.git')
    if previous:
        extract(old,previous,mirror)
    else:
        b.git(work,'init','--bare','--template=',str(mirror))
    # No origin config or credentials persisted. Prune only the new generation.
    for ref in b.refs(mirror):
        if ref.startswith('refs/cybra-backup-'): b.git(mirror,'update-ref','-d',ref)
    b.git(mirror,'fetch','--no-tags','--prune',url,'+refs/heads/*:refs/heads/*','+refs/tags/*:refs/tags/*')
    remote=b.git(mirror,'ls-remote','--symref',url,'HEAD')
    for line in remote.splitlines():
        if line.startswith('ref: refs/heads/') and line.endswith('\tHEAD'):
            ref=line.split('\t')[0][5:]
            if b.git(mirror,'show-ref','--verify',ref,check=False) is not None:
                b.git(mirror,'symbolic-ref','HEAD',ref)
    require(b.git(mirror,'rev-parse','--is-shallow-repository')=='false','remote mirror is shallow')
    row=b.snapshot(mirror,stage,work,i,False)
    row.update(kind='remote',name=name,source=url)
    return row


def archived_refs(row):
    # Include the helper's private HEAD retention ref in the exact archived map.
    require('archive_refs' in row,'backup engine does not support exact refs')
    row['ref_map']=row.pop('archive_refs')
    return row


def update(store,roots,local_only,exclude=()):
    store.mkdir(parents=True,exist_ok=True); snapshots=store/'snapshots'; snapshots.mkdir(exist_ok=True)
    old=selected(store); previous={}
    if old:
        previous={r['name']:r for r in load(old)['repositories'] if r.get('kind')=='remote'}
    stage=Path(tempfile.mkdtemp(prefix='.incomplete-',dir=snapshots))
    rows=[]
    try:
        with tempfile.TemporaryDirectory(prefix='cybra-pack-') as tmp:
            work=Path(tmp)
            if not local_only:
                for name,url in catalog(store/'remotes.json').items():
                    print('UPDATE_REMOTE='+name,flush=True)
                    p=previous.get(name)
                    if p and p['source']!=url: p=None
                    rows.append(archived_refs(remote_snapshot(name,url,stage,work,len(rows)+1,old,p)))
            for src in b.discover(roots,[store,work,*exclude]):
                print('SAVE_LOCAL='+str(src),flush=True)
                row=b.snapshot(src,stage,work,len(rows)+1,False)
                row.update(kind='local',name=src.name)
                rows.append(archived_refs(row))
        require(rows,'no repositories selected')
        atom_json(stage/'manifest.json',{'schema':2,'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'repositories':rows})
        (stage/'SHA256SUMS').write_text(''.join(b.checksum(p)+'  '+p.name+'\n' for p in sorted(stage.iterdir()) if p.is_file()))
        load(stage)
        final=snapshots/('git-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid.uuid4().hex[:8])
        stage.rename(final)
        atom_json(store/'RESTORE.json',{'schema':2,'snapshot':final.name,'manifest_sha256':b.checksum(final/'manifest.json')})
        print('UPDATE_OK='+str(final),flush=True)
    finally:
        if stage.exists(): shutil.rmtree(stage)


def restore(snap,destination):
    m=load(snap)
    require(not destination.exists() and not destination.is_symlink(),'restore destination already exists')
    destination.parent.mkdir(parents=True,exist_ok=True)
    stage=Path(tempfile.mkdtemp(prefix='.restore-',dir=destination.parent))
    try:
        for row in m['repositories']:
            print('RESTORE='+row['archive'],flush=True)
            extract(snap,row,stage/row['archive'])
        atom_json(stage/'RESTORED.json',m)
        require(not destination.exists(),'destination appeared during restore')
        stage.rename(destination)
        print('RESTORE_OK='+str(destination))
    finally:
        if stage.exists(): shutil.rmtree(stage)


def copy_pack(store,dest):
    require(dest!=BASE and dest!=store and store not in dest.parents and dest not in store.parents,'choose a separate portable folder')
    snap=selected(store); require(snap is not None,'no snapshot')
    load(snap)
    dest.mkdir(parents=True,exist_ok=True)
    target=dest/'git-store'; target.mkdir(exist_ok=True)
    with (target/'update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        # Never overwrite a differing installed script or remote catalog.
        files=[(BASE/name,dest/name) for name in ('cybra-autopack.py','cybra-git-backup.py')]
        if (store/'remotes.json').exists(): files.append((store/'remotes.json',target/'remotes.json'))
        for src,out in files:
            require(not out.is_symlink() and (not out.exists() or (out.is_file() and b.checksum(src)==b.checksum(out))),'destination program/catalog differs: '+out.name)
            if not out.exists():
                with out.open('xb') as f: f.write(src.read_bytes()); f.flush(); os.fsync(f.fileno())
        folder=target/'snapshots'; folder.mkdir(exist_ok=True)
        # Copy only the selected generation. Previous generations on both media are retained.
        out=folder/snap.name
        if out.exists():
            load(out); require((out/'SHA256SUMS').read_bytes()==(snap/'SHA256SUMS').read_bytes(),'snapshot name collision')
        else: b.copy_verified(snap,folder)
        load(out)
        atom_json(target/'RESTORE.json',{'schema':2,'snapshot':out.name,'manifest_sha256':b.checksum(out/'manifest.json')})
        print('COPY_OK='+str(dest))


def main():
    os.umask(0o077)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',choices=['update','verify','restore','copy'],nargs='?',default='update')
    p.add_argument('--store',type=Path,default=BASE/'git-store')
    p.add_argument('--root',type=Path,action='append',default=[])
    p.add_argument('--local-only',action='store_true')
    p.add_argument('--to',type=Path)
    p.add_argument('--snapshot',help='restore/verify a prior snapshot by name')
    a=p.parse_args(); store=a.store.resolve()
    store.mkdir(parents=True,exist_ok=True)
    # flock may not be available on all external mounts; fail rather than race.
    with (store/'update.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        if a.action=='update':
            update(store,[r.resolve(strict=True) for r in a.root],a.local_only)
        elif a.action=='copy':
            require(a.to is not None,'copy requires --to PORTABLE_FOLDER')
            copy_pack(store,a.to.expanduser().resolve())
        else:
            if a.snapshot:
                require(re.fullmatch(r'git-[A-Za-z0-9-]+',a.snapshot),'invalid snapshot name')
                snap=store/'snapshots'/a.snapshot
            else: snap=selected(store)
            require(snap is not None and snap.is_dir() and not snap.is_symlink(),'no snapshot')
            if a.action=='verify': print('VERIFY_OK='+str(len(load(snap)['repositories'])))
            else:
                require(a.to is not None,'restore requires --to NEW_DIRECTORY')
                dest=a.to.expanduser().resolve()
                require(store!=dest and store not in dest.parents,'restore outside backup store')
                restore(snap,dest)

if __name__=='__main__':
    try: main()
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,tarfile.TarError) as e:
        print('AUTOPACK_BLOCKED: '+str(e),file=sys.stderr); sys.exit(2)
