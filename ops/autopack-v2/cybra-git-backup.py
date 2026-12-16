#!/usr/bin/env python3
"""CYBRA Git backup: local first, verified second copy on USB. Python 3.8+."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import uuid
from urllib.parse import urlsplit

CHUNK = 512 * 1024 * 1024  # FAT32 compatible, including large repositories
PRUNE = {'.git', 'node_modules', '.cache', '.pm2', '.npm', '.cargo', '.rustup',
         '.venv', 'venv', '__pycache__', 'storage', 'cybra-git-backups'}
ENV = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
ENV.update(GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0')


def git(repo, *args, check=True):
    try:
        p = subprocess.run(['git', '-C', str(repo), *args], env=ENV,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1800)
    except subprocess.TimeoutExpired:
        raise RuntimeError('git ' + args[0] + ' failed: GIT_TIMEOUT') from None
    if check and p.returncode:
        # Do not print Git stderr: remote URLs can contain credentials.
        err = p.stderr.decode('utf-8', 'replace').lower()
        reason = next((label for label, markers in [('AUTH_FAILED', ('authentication failed','could not read username','permission denied','repository not found')), ('NETWORK_INTERRUPTED', ('early eof','rpc failed','connection reset','connection abort','unexpected disconnect','could not resolve host','timed out')), ('DISK_FULL', ('no space left','disk full')), ('OBJECT_CORRUPTION', ('corrupt','bad object','invalid index-pack'))] if any(m in err for m in markers)), 'UNCLASSIFIED')
        raise RuntimeError('git ' + args[0] + ' failed (exit %d): ' % p.returncode + reason)
    return p.stdout.decode('utf-8', 'surrogateescape').strip() if p.returncode == 0 else None


def checksum(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def refs(repo):
    result = {}
    for line in git(repo, 'for-each-ref', '--format=%(refname) %(objectname) %(symref)').splitlines():
        n, sha, *sym = line.split(' ')
        result[n] = (sha, sym[0] if sym else '')
    return result


def head(repo):
    return (git(repo, 'rev-parse', '--verify', 'HEAD', check=False),
            git(repo, 'symbolic-ref', '-q', 'HEAD', check=False))


def discover(roots, excluded):
    repos = set()
    def error(exc):
        raise exc
    for root in roots:
        for base, dirs, files in os.walk(root, followlinks=False, onerror=error):
            p = Path(base)
            if any(p == e or e in p.parents for e in excluded):
                dirs[:] = []
                continue
            if (p / '.git').exists():
                repos.add(p.resolve())
            elif 'HEAD' in files and 'objects' in dirs and 'refs' in dirs:
                if git(p, 'rev-parse', '--is-bare-repository', check=False) == 'true':
                    repos.add(p.resolve())
                    dirs[:] = []
                    continue
            dirs[:] = sorted(d for d in dirs if d not in PRUNE and not (p / d).is_symlink()
                             and not any(p / d == e for e in excluded))
    return sorted(repos)


class Parts:
    def __init__(self, folder, prefix):
        self.folder, self.prefix = folder, prefix
        self.f, self.paths, self.size = None, [], 0
    def write(self, data):
        original = len(data)
        view = memoryview(data)
        while view:
            if self.f is None or self.size == CHUNK:
                self.close()
                p = self.folder / ('%s.part-%05d' % (self.prefix, len(self.paths)))
                self.paths.append(p)
                self.f = p.open('xb')
                self.size = 0
            n = min(len(view), CHUNK - self.size)
            self.f.write(view[:n]); self.size += n; view = view[n:]
        return original
    def close(self):
        if self.f is not None:
            self.f.flush(); os.fsync(self.f.fileno()); self.f.close(); self.f = None


def complete_origin(src, bare):
    url = git(src, 'remote', 'get-url', 'origin', check=False)
    if not url:
        if git(bare, 'rev-parse', '--is-shallow-repository') == 'true':
            raise RuntimeError('shallow repository has no origin for --complete')
        return None
    parsed = urlsplit(url)
    safe_https = (parsed.scheme == 'https' and parsed.hostname and not parsed.username
                  and not parsed.password and not parsed.query and not parsed.fragment)
    safe_ssh = (parsed.scheme == 'ssh' and parsed.hostname and not parsed.password
                and not parsed.query and not parsed.fragment)
    scp = bool(re.fullmatch(r'[A-Za-z0-9_.-]+@[A-Za-z0-9.-]+:[A-Za-z0-9_./-]+', url))
    local = Path(url).is_absolute() and Path(url).is_dir()
    if not (safe_https or safe_ssh or scp or local):
        raise RuntimeError('origin URL rejected; use a clean HTTPS/SSH remote')
    namespace = 'refs/cybra-origin-' + uuid.uuid4().hex
    args = ['fetch', '--no-tags']
    if git(bare, 'rev-parse', '--is-shallow-repository') == 'true':
        args += ['--unshallow']
    git(bare, *args, url, '+refs/heads/*:' + namespace + '/heads/*',
        '+refs/tags/*:' + namespace + '/tags/*')
    if git(bare, 'rev-parse', '--is-shallow-repository') == 'true':
        raise RuntimeError('origin did not provide complete history')
    return namespace


def snapshot(src, stage, scratch, i, complete):
    before, h = refs(src), head(src)
    shallow_src = git(src, 'rev-parse', '--is-shallow-repository') == 'true'
    bare_src = git(src, 'rev-parse', '--is-bare-repository') == 'true'
    dirty = False if bare_src else bool(git(src, 'status', '--porcelain', '--untracked-files=normal'))
    ident = '%04d-%s' % (i, re.sub(r'[^A-Za-z0-9_.-]', '_', src.name)[:70])
    bare = scratch / (ident + '.git')
    git(scratch, 'init', '--bare', '--template=', str(bare))
    extra = 'refs/cybra-backup-' + uuid.uuid4().hex + '/head'
    fetch = ['fetch', '--update-shallow', '--no-tags', str(src)]
    if before: fetch.append('+refs/*:refs/*')
    if h[0]: fetch.append('+HEAD:' + extra)
    if before or h[0]: git(bare, *fetch)
    # Preserve symbolic refs and source HEAD, including detached HEAD and unborn branches.
    for name, (sha, sym) in before.items():
        if sym: git(bare, 'symbolic-ref', name, sym)
    if h[1]: git(bare, 'symbolic-ref', 'HEAD', h[1])
    elif h[0]: git(bare, 'update-ref', '--no-deref', 'HEAD', h[0])
    namespace = complete_origin(src, bare) if complete else None
    actual = refs(bare)
    if any(actual.get(n) != v for n, v in before.items()) or head(bare) != h:
        raise RuntimeError('ref or HEAD mismatch')
    if refs(src) != before or head(src) != h:
        raise RuntimeError('source changed during backup; rerun')
    git(bare, 'fsck', '--full', '--no-reflogs')
    shallow = git(bare, 'rev-parse', '--is-shallow-repository') == 'true'
    for n in ('FETCH_HEAD', 'ORIG_HEAD'):
        (bare / n).unlink(missing_ok=True)
    writer = Parts(stage, ident + '.tar.gz')
    try:
        with tarfile.open(fileobj=writer, mode='w|gz', compresslevel=3) as t:
            t.add(bare, arcname=bare.name, recursive=True)
    finally:
        writer.close()
    shutil.rmtree(bare)
    return {'source': str(src), 'archive': ident + '.git', 'parts': [p.name for p in writer.paths],
            'head': h[0], 'head_ref': h[1], 'refs': len(before), 'source_shallow': shallow_src,
            'shallow': shallow, 'dirty_worktree_not_saved': dirty, 'origin_refs_namespace': namespace,
            'archive_refs': {n: list(v) for n, v in actual.items()}}


def write_manifest(stage, rows, mode):
    meta = {'schema': 1, 'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'scope': 'Git committed objects reachable from local refs and HEAD; not working files or reflogs',
            'origin_fetch': mode, 'repositories': rows}
    (stage / 'manifest.json').write_text(json.dumps(meta, ensure_ascii=True, indent=2) + '\n', encoding='utf-8')
    files = sorted(p for p in stage.iterdir() if p.is_file())
    (stage / 'SHA256SUMS').write_text(''.join(checksum(p) + '  ' + p.name + '\n' for p in files), encoding='ascii')


def verify(folder):
    expected = {}
    for line in (folder / 'SHA256SUMS').read_text(encoding='ascii').splitlines():
        digest, sep, name = line.partition('  ')
        if not sep or not re.fullmatch('[0-9a-f]{64}', digest) or not re.fullmatch('[A-Za-z0-9_.-]+', name) or name in ('.', '..', 'SHA256SUMS') or name in expected:
            raise ValueError('invalid checksum manifest')
        expected[name] = digest
    if not expected or 'manifest.json' not in expected:
        raise ValueError('empty manifest')
    actual = {p.name for p in folder.iterdir()}
    if actual != set(expected) | {'SHA256SUMS'}:
        raise ValueError('unexpected files')
    for name, digest in expected.items():
        p = folder / name
        if p.is_symlink() or not p.is_file() or checksum(p) != digest:
            raise ValueError('checksum mismatch: ' + name)
    return len(expected)


def copy_verified(source, usb):
    final = usb / source.name
    if final.exists():
        raise FileExistsError(str(final))
    if shutil.disk_usage(usb).free < sum(p.stat().st_size for p in source.iterdir()) + 1024 * 1024:
        raise RuntimeError('insufficient USB space')
    stage = Path(tempfile.mkdtemp(prefix='.cybra-copy-', dir=usb))
    try:
        for p in source.iterdir():
            with p.open('rb') as inp, (stage / p.name).open('xb') as out:
                shutil.copyfileobj(inp, out, 1024 * 1024)
                out.flush(); os.fsync(out.fileno())
        verify(stage)
        stage.rename(final)
        verify(final)
        return final
    finally:
        if stage.exists(): shutil.rmtree(stage)


def usb_dir(path, local):
    p = path.resolve(strict=True)
    if not p.is_dir(): raise ValueError('USB path is not a directory')
    if p == local or local in p.parents or p in local.parents or p.stat().st_dev == local.stat().st_dev:
        raise ValueError('USB and local backup must be on distinct filesystems')
    return p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', action='append', type=Path, help='scan root; repeat for multiple roots; default HOME')
    parser.add_argument('--local', type=Path, default=Path.home()/'cybra-git-backups')
    parser.add_argument('--usb', type=Path, help='existing writable directory on mounted USB')
    parser.add_argument('--complete', action='store_true', help='also fetch all origin branches/tags and unshallow; network and auth needed')
    parser.add_argument('--verify', type=Path, help='verify a completed snapshot only')
    parser.add_argument('--copy', type=Path, help='copy an existing verified snapshot to USB, without rebuilding')
    args = parser.parse_args()
    os.umask(0o077)
    if args.verify:
        print('SHA256_OK=%d' % verify(args.verify)); return 0
    if args.copy:
        if not args.usb: parser.error('--copy needs --usb')
        src = args.copy.resolve(strict=True); verify(src)
        print('USB_BACKUP=' + str(copy_verified(src, usb_dir(args.usb, src)))); return 0
    local = args.local.resolve(); local.mkdir(parents=True, exist_ok=True)
    roots = [p.resolve(strict=True) for p in (args.root or [Path.home()])]
    usb = None
    if args.usb:
        try: usb = usb_dir(args.usb, local)
        except (OSError, ValueError) as exc:
            print('USB_NOT_READY: ' + str(exc) + '; creating local copy first', file=sys.stderr)
    repos = discover(roots, [local] + ([usb] if usb else []))
    if not repos: raise RuntimeError('no Git repositories found')
    print('GIT_REPOSITORIES=%d' % len(repos), flush=True)
    name = 'git-' + datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '-' + uuid.uuid4().hex[:8]
    stage = Path(tempfile.mkdtemp(prefix='.incomplete-', dir=local))
    try:
        with tempfile.TemporaryDirectory(prefix='.work-', dir=local) as work:
            rows = []
            for i, src in enumerate(repos, 1):
                print('[%d/%d] %s' % (i, len(repos), src), flush=True)
                rows.append(snapshot(src, stage, Path(work), i, args.complete))
        write_manifest(stage, rows, args.complete)
        print('LOCAL_SHA256_OK=%d' % verify(stage))
        final = local/name; stage.rename(final)
    except BaseException:
        print('INCOMPLETE_LOCAL=' + str(stage), file=sys.stderr)
        raise
    print('LOCAL_BACKUP=' + str(final), flush=True)
    print('SHALLOW_REPOSITORIES=%d' % sum(r['shallow'] for r in rows))
    print('DIRTY_WORKTREES_NOT_SAVED=%d' % sum(r['dirty_worktree_not_saved'] for r in rows))
    if usb:
        print('USB_BACKUP=' + str(copy_verified(final, usb)))
        print('USB_SHA256_OK')
    elif args.usb:
        print('USB_COPY_PENDING', file=sys.stderr); return 2
    else: print('USB_COPY_NOT_REQUESTED')
    return 0


if __name__ == '__main__':
    try: sys.exit(main())
    except (OSError, RuntimeError, ValueError) as exc:
        print('BACKUP_FAILED: ' + str(exc), file=sys.stderr); sys.exit(1)
