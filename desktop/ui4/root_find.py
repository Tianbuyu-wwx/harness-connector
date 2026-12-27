# SPDX-License-Identifier: GPL-3.0-only
"""On-demand Windows project lookup. No writes, grants, watchers or indexing."""
import ctypes
import heapq
from itertools import chain
import os
from pathlib import Path
import re
import stat
import time

import path_match as pm
import project_ops as ops

MAX_DIRS = 1800
MAX_ENTRIES = 40000
MAX_PER_DIR = 768
MAX_SECONDS = 1.6
MAX_READS = 120
MAX_BYTES = 12 * 1024 * 1024
MAX_DEPTH = 16
MAX_RESULTS = 24
_SKIP = pm._SKIP | frozenset("""
    windows winnt msocache boot recovery installer programdata perflogs
    documentsandsettings drivers system32 systemapps systemresources
    windows.old windowsapps winsxs packages nuget cache data_cache envs
    miniconda3 anaconda3 pipcache roaming localappdata
    docker podman containers recyclebin credential credentials passwords
""".split()) | {'program files', 'program files (x86)', 'system volume information',
                'documents and settings', 'local settings'}
_COMMON = ('项目', '代码', '开发', 'Projects', 'Code', 'Repos', 'Work', 'Workspace', 'Dev')


def _fixed():
    """Drive type is checked before attempting to touch a filesystem path."""
    if os.name != 'nt':
        return []
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    mask = api.GetLogicalDrives()
    letters = [chr(65+i) + ':/' for i in range(26) if mask & 1 << i]
    return [Path(s) for s in letters if api.GetDriveTypeW(s) == 3]


def _local(p):
    return (p.is_absolute() and re.fullmatch('[A-Za-z]:', p.drive)
            and '..' not in p.parts)


def _name(name):
    return (not name.startswith(('.', '$')) and name.casefold() not in _SKIP
            and pm._valid_key(name + '/a.py'))


def _directory(st):
    return stat.S_ISDIR(st.st_mode) and pm._ordinary(st)


def _safe_start(path, drives, scope):
    if not _local(path) or Path(path.anchor) not in drives:
        return False
    if scope is not None and not any(path.is_relative_to(start) for start in scope):
        return False
    # Check links component by component before resolving anything, including
    # the ancestors above an explicitly provided (e.g. temporary) search tree.
    here = Path(path.anchor)
    try:
        for part in path.parts[1:]:
            here /= part
            if scope and not any(here.is_relative_to(start) for start in scope):
                st = here.lstat()
                if (not stat.S_ISDIR(st.st_mode) or stat.S_ISLNK(st.st_mode)
                        or st.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                    return False
            elif not _name(part) or not _directory(here.lstat()):
                return False
        return here == Path(path.anchor) or here.resolve(strict=True) == here
    except (OSError, ValueError):
        return False


def _anchors(files):
    result = []
    seen = set()
    for f in files:
        key = ops.pathkey(f['path'])
        ops.check(key.casefold() not in seen and len(seen) < 100, '授权文件重复或数量过多。')
        seen.add(key.casefold())
        if f['original'] is None or any(not _name(s) for s in key.split('/')[:-1]):
            continue
        known = {pm._text(b) for b in (f['original'], f['current']) if b}
        known = {text for text in known if text.strip()}
        if known:
            sizes = pm._sizes(f['original']) | pm._sizes(f['current'])
            result.append((key, key.partition('/')[0].casefold(), sizes, known))
    # Prefer more distinctive, nested paths over ubiquitous top-level files.
    return sorted(result, key=lambda item: (-item[0].count('/'), -max(item[2])))


def _metadata(root, key):
    path = root
    parts = key.split('/')
    for part in parts[:-1]:
        path /= part
        if not _directory(path.lstat()):
            return None
    st = (path / parts[-1]).lstat()
    if (stat.S_ISREG(st.st_mode) and pm._ordinary(st) and st.st_nlink == 1
            and 0 < st.st_size <= ops.LIMIT):
        return st.st_size


def _seeds(old, drives, scope):
    if scope is not None:
        yield from scope
        if any(old.parent.is_relative_to(p) for p in scope):
            yield old.parent
        return
    yield old.parent
    for drive in drives:
        yield drive
        yield drive / old.name
        yield drive.joinpath(*old.parts[1:])
        yield drive.joinpath(*old.parent.parts[1:])
    yield old.parent.parent
    home = Path.home()
    for name in ('Desktop', 'Documents', 'Downloads', 'source', *_COMMON):
        yield home / name
    for name in _COMMON:
        for drive in drives:
            yield drive / name


def _mirrors(old, drives, scope):
    """Search equal relative locations before traversing any wider tree."""
    if scope is None:
        return {drive.joinpath(*old.parts[1:]) for drive in drives
                if drive != Path(old.anchor)}
    relative = [old.relative_to(s) for s in scope if old.is_relative_to(s)]
    return {s / rel for s in scope for rel in relative if s / rel != old}


def _near(base, live):
    # Short generic snippets and highly repetitive content do not provide a
    # reliable similarity anchor. Only compare the approved original text.
    if (min(len(base), len(live)) < 24 or
            min(len(base), len(live)) < .78 * max(len(base), len(live)) or
            len(set(base.strip())) < 8):
        return False
    if pm._similarity(base, live) >= .90:
        return True
    # Large files may exceed the sequence comparison budget. A bounded
    # prefix/suffix test can still prove that a single small edit is local.
    limit = min(len(base), len(live))
    left = len(os.path.commonprefix((base, live)))
    right = len(os.path.commonprefix((base[::-1], live[::-1])))
    return min(limit, left + right) >= .92 * max(len(base), len(live))


def discover(old, files, *, roots=None, identity=None, manual=None, copies=False):
    """Find candidate roots. The caller confirms and rechecks before any use.

    Optional roots restrict all probes. Manual checks exactly the supplied
    directory. Copy discovery lists alternatives and never preselects one.
    Truncation concerns search coverage, never a permission grant.
    """
    old = Path(old)
    ops.check(_local(old) and old.name, '原项目目录无效。')
    files = list(files)
    anchors = _anchors(files)
    output = dict(candidates=[], truncated=False, scanned=0)
    if not anchors:
        return output
    drives = _fixed()
    scope = None if roots is None else [
        Path(r) for r in roots if _local(Path(r)) and Path(Path(r).anchor) in drives]
    ident = tuple(map(str, identity or ()))
    if len(ident) != 2 or ident[1] == '0':
        ident = ()
    exact = Path(manual) if manual is not None else None
    if not copies and ident and scope is None and exact is None and _safe_start(old.parent, drives, None):
        # Most renames keep the parent. Locate the original Windows directory
        # record without opening any sibling files or scanning other drives.
        until = time.monotonic() + .12
        try:
            with os.scandir(old.parent) as entries:
                for pos, entry in enumerate(entries):
                    if pos >= MAX_PER_DIR or time.monotonic() >= until:
                        break
                    output['scanned'] += 1
                    if not entry.is_dir(follow_symlinks=False) or not _name(entry.name):
                        continue
                    child = old.parent / entry.name
                    st = child.lstat()
                    if _directory(st) and ident == (str(st.st_dev), str(st.st_ino)):
                        verified = discover(old, files, identity=ident, manual=child)
                        if verified['candidates'] and verified['candidates'][0]['auto']:
                            verified['scanned'] += output['scanned']
                            return verified
                        break
        except OSError:
            pass
    starts = [exact] if exact is not None else _seeds(old, drives, scope)
    mirrors = _mirrors(old, drives, scope) if copies and exact is None else set()
    originals = {f['path']: f['original'] for f in files} if copies else {}
    queue, seen, hits = [], set(), []
    total_bytes = reads = visits = 0
    deadline = time.monotonic() + MAX_SECONDS
    prefixes = {a[1] for a in anchors}
    for p in chain(sorted(mirrors), starts):
        if time.monotonic() >= deadline:
            output['truncated'] = True
            break
        if p not in seen and _safe_start(p, drives, scope):
            seen.add(p)
            heapq.heappush(queue, (-1 if p in mirrors else 0, 0, 0, p))

    while queue:
        if (visits >= MAX_DIRS or output['scanned'] >= MAX_ENTRIES
                or time.monotonic() >= deadline or len(hits) >= MAX_RESULTS):
            output['truncated'] = True
            break
        _, _, depth, root = heapq.heappop(queue)
        visits += 1
        present = set()
        try:
            st = root.lstat()
            if root.name and (not _directory(st) or root.resolve(strict=True) != root):
                continue
            same_id = ident == (str(st.st_dev), str(st.st_ino))
            if exact is not None:
                present = prefixes
            else:
                with os.scandir(root) as entries:
                    for pos, entry in enumerate(entries):
                        if (output['scanned'] >= MAX_ENTRIES or
                                (output['scanned'] % 128 == 0 and time.monotonic() >= deadline)):
                            output['truncated'] = True
                            break
                        if pos >= MAX_PER_DIR:
                            # A single large folder should not consume the
                            # budget for other drives. Probe exact paths here.
                            output['truncated'] = True
                            present = set(prefixes)
                            break
                        output['scanned'] += 1
                        name = entry.name.casefold()
                        if name in prefixes:
                            present.add(name)
                        if not entry.is_dir(follow_symlinks=False) or not _name(entry.name):
                            continue
                        child = root / entry.name
                        if child in seen:
                            continue
                        info = entry.stat(follow_symlinks=False)
                        if not _directory(info):
                            continue
                        if depth >= MAX_DEPTH:
                            output['truncated'] = True
                            continue
                        seen.add(child)
                        rank = 0.5 if name == old.name.casefold() else depth + 1
                        heapq.heappush(queue, (rank, -info.st_mtime_ns, depth + 1, child))
        except OSError:
            output['truncated'] = True
            continue
        if not present or not root.name or root == old:
            continue
        count = 0
        identical = near = 0
        same_name = old.name.casefold() == root.name.casefold()
        for key, first, sizes, known in anchors:
            if first not in present:
                continue
            try:
                size = _metadata(root, key)
                # Do not open arbitrary files of a similar length. Approximate
                # matching only applies to a previously approved relative path.
                fuzzy = (copies and size and (same_name or exact is not None or
                         count or len(present) >= 2) and
                         .70 * len(originals[key]) <= size <= 1.45 * len(originals[key]))
                if size not in sizes and not fuzzy:
                    continue
                if reads >= MAX_READS or total_bytes + size > MAX_BYTES or time.monotonic() >= deadline:
                    output['truncated'] = True
                    break
                total_bytes += size
                reads += 1
                _, raw = ops.on_disk(root, key)
                text = pm._text(raw)
                if text in known:
                    count += 1
                    if copies and raw == originals[key]:
                        identical += 1
                elif fuzzy and _near(pm._text(originals[key]), text):
                    near += 1
            except (OSError, ValueError):
                continue
        if copies:
            if count or near:
                pending = len(anchors) - count - near
                evidence = [(identical, '原文一致'), (count - identical, '文本或副本一致'),
                            (near, '内容相似'), (pending, '待核对')]
                detail = '，'.join(f'{n} 个文件{label}' for n, label in evidence if n)
                item = dict(root=str(root), auto=False, detail=detail, exact=identical,
                            equivalent=count - identical, similar=near, unverified=pending)
                rank = (-identical, -count, -near, root not in mirrors, not same_name)
                hits.append((rank, item))
            continue
        if count:
            detail = ('原目录标识一致，' if same_id else '') + f'{count} 个授权文件的路径和内容一致'
            hits.append((same_id, count, dict(root=str(root), detail=detail, auto=False)))
            if same_id and scope is None:
                break
    if copies:
        hits.sort(key=lambda h: (h[0], h[1]['root'].casefold()))
        output['candidates'] = [item for _, item in hits]
        return output
    hits.sort(key=lambda h: (not h[0], -h[1], h[2]['root'].casefold()))
    if hits:
        same, count, best = hits[0]
        best['auto'] = ((same and sum(h[0] for h in hits) == 1)
                        or (count >= 2 and len(hits) == 1))
    output['candidates'] = [item for _, _, item in hits]
    return output
