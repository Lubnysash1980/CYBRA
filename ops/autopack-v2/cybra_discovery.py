"""Bounded removable-media discovery. Never enroll or write to unknown media."""
import os
from itertools import islice
from pathlib import Path
from cryptography.exceptions import InvalidTag

DEPTH = 2
LIMIT = 256


def children(p):
    try:
        with os.scandir(p) as entries:
            return [Path(e.path) for e in islice(entries, LIMIT) if e.is_dir(follow_symlinks=False)]
    except OSError:
        return []


def roots(home, extra=()):
    raw = [Path(x) for x in extra]
    # Termux aliases may be symlinks; do not follow links inside scans.
    raw += [home/'storage'/'shared']
    try:
        raw += list((home/'storage').glob('external-*'))
        raw += list((home/'storage').glob('usb-*'))
    except OSError:
        pass
    for parent in (Path('/storage'), Path('/mnt/media_rw'), Path('/mnt/usb')):
        raw += [p for p in children(parent) if p.name not in ('emulated','self')]
    result = set()
    for p in raw:
        try:
            p = p.expanduser().resolve(strict=True)
            if p.is_dir() and p != Path('/'):
                result.add(p)
        except (OSError, RuntimeError):
            pass
    return sorted(result)


def probe(p):
    try:
        v = os.statvfs(p)
        return {'writable_hint': os.access(p, os.W_OK | os.X_OK) and not bool(v.f_flag & getattr(os, 'ST_RDONLY', 1)),
                'free_bytes': v.f_bavail * v.f_frsize, 'filesystem': p.stat().st_dev}
    except OSError:
        return {'writable_hint': False, 'free_bytes': None, 'filesystem': None}


def scan(roots, identify):
    found = {}
    for root in roots:
        queue = [(root, 0)]
        count = 0
        while queue and count < LIMIT:
            p, depth = queue.pop(0)
            count += 1
            if p.is_symlink():
                continue
            marker = p/'VAULT.enc'
            if marker.is_file() or marker.is_symlink():
                ident = identify(p)
                if ident:
                    found.setdefault(ident, set()).add(p)
                # Never descend into a vault, even with an unknown key.
                continue
            if depth < DEPTH:
                queue.extend((child, depth+1) for child in children(p) if not child.name.startswith('.'))
    return found


def overlap(a, b):
    return a == b or a in b.parents or b in a.parents


def discover(config, state, key, identify_media, search_roots):
    """Mutate only validated registered paths in config; caller owns lock."""
    def identify(p):
        try:
            return identify_media(p, key)
        except (OSError, ValueError, KeyError, TypeError, InvalidTag):
            return None
    slots = config['slots']
    result = []
    found = None
    for slot in slots:
        old = Path(slot['path'])
        current_id = identify(old)
        ident = slot['vault_id']
        path = old
        reason = 'READY'
        matches = 0
        if current_id != ident:
            if found is None:
                found = scan(search_roots, identify)
            options = found.get(ident, set())
            matches = len(options)
            if matches > 1:
                reason = 'AMBIGUOUS_MEDIA'
            elif matches == 0:
                reason = 'IDENTITY_MISMATCH' if current_id is not None else 'MEDIA_MISSING_OR_UNREADABLE'
            else:
                candidate = next(iter(options))
                if overlap(candidate, state) or any(overlap(candidate, Path(other['path'])) for other in slots if other is not slot):
                    reason = 'PATH_CONFLICT'
                elif identify(candidate) != ident:
                    reason = 'MEDIA_CHANGED'
                else:
                    path = candidate
                    reason = 'RELOCATED'
                    slot['path'] = str(path)
        authenticated = reason in ('READY','RELOCATED')
        info = probe(path) if authenticated else {'writable_hint': False, 'free_bytes': None, 'filesystem': None}
        available = authenticated and info['writable_hint'] and info['free_bytes'] is not None and info['free_bytes'] > 0
        result.append({'slot': slot['name'], 'path': str(path), 'previous_path': str(old) if reason == 'RELOCATED' else None,
                       'status': reason if not authenticated or available else 'READ_ONLY_OR_FULL',
                       'identity_ok': authenticated, 'ready': available, 'matches': matches, **info})
    return result
