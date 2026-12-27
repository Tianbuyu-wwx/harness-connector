# SPDX-License-Identifier: GPL-3.0-only
"""On-demand, read-only discovery of relocated project files and text rebasing.

Only paths and short explanations leave scan(). Its suggestions are never grants.
Before applying a suggestion the caller must re-read and verify the files.
"""
from collections import Counter, defaultdict, deque
from difflib import SequenceMatcher
import os
from pathlib import Path, PurePosixPath
import stat

import project_ops as ops

MAX_ENTRIES = 12000
MAX_READS = 192
MAX_FUZZY = 256
MAX_BYTES = 12 * 1024 * 1024
MAX_COMPARE = 4_000_000
_SKIP = frozenset("""
    __pycache__ node_modules vendor venv env site-packages dist build target
    runtime models weights checkpoints cache caches tmp temp coverage out outputs
    logs audit artifacts backups backup _history __pypackages__ packages
    credentials secrets passwords keys private appdata
""".split())
_DISALLOWED = (stat.FILE_ATTRIBUTE_REPARSE_POINT | stat.FILE_ATTRIBUTE_HIDDEN
               | stat.FILE_ATTRIBUTE_SYSTEM | stat.FILE_ATTRIBUTE_OFFLINE)
_BOM = b'\xef\xbb\xbf'


def _text(raw):
    return ops.safe_bytes(raw).removeprefix('\ufeff').replace('\r\n', '\n')


def _edits(base, side):
    # Trim shared ends first. Limit expensive comparisons on repetitive text.
    lo = 0
    end = len(base)
    stop = len(side)
    while lo < min(end, stop) and base[lo] == side[lo]:
        lo += 1
    while lo < min(end, stop) and base[end - 1] == side[stop - 1]:
        end -= 1
        stop -= 1
    if (end - lo) * (stop - lo) > MAX_COMPARE:
        raise ValueError('变动范围过大，请手动合并。')
    matcher = SequenceMatcher(None, base[lo:end], side[lo:stop], autojunk=False)
    return [(lo + a, lo + b, tuple(side[lo+c:lo+d]))
            for tag, a, b, c, d in matcher.get_opcodes() if tag != 'equal']


def merge(original: bytes, current: bytes, disk: bytes) -> bytes:
    """Combine disjoint line changes once, keeping the new file's encoding."""
    if original is None:
        if disk is not None:
            raise ValueError('新文件已存在，不能覆盖。')
        ops.safe_bytes(current)
        return current
    if disk is None:
        raise ValueError('目标文件不存在。')
    base, staged, live = map(_text, (original, current, disk))
    if staged == live or staged == base:
        return disk
    if disk == original:
        return current
    if b'\r\n' in disk and b'\n' in disk.replace(b'\r\n', b''):
        raise ValueError('磁盘文件混用换行符，请手动合并。')
    if live == base:
        combined = staged
    else:
        lines = base.splitlines(keepends=True)
        local = _edits(lines, staged.splitlines(keepends=True))
        remote = _edits(lines, live.splitlines(keepends=True))
        # Deduplicate identical edits. Insertions at an interval's boundary are
        # disjoint. Different insertions at the same position are ambiguous.
        edits = sorted(set(local + remote))
        result = []
        cursor = 0
        insertion = None
        for start, end, replacement in edits:
            if start < cursor or (start == end and start == insertion):
                raise ValueError('副本和磁盘修改了相同位置，请手动合并。')
            insertion = start if start == end else None
            result.extend(lines[cursor:start])
            result.extend(replacement)
            cursor = end
        result.extend(lines[cursor:])
        if any(not line.endswith(('\n','\r')) for line in result[:-1]):
            raise ValueError('相邻修改可能造成两行拼接，请手动合并。')
        combined = ''.join(result)
    if b'\r\n' in disk:
        combined = combined.replace('\n', '\r\n')
    raw = (_BOM if disk.startswith(_BOM) else b'') + combined.encode('utf8')
    ops.safe_bytes(raw)
    return raw


def _ordinary(st):
    return not (getattr(st, 'st_file_attributes', 0) & _DISALLOWED or stat.S_ISLNK(st.st_mode))


def _existing(root, key):
    """Distinguish missing parents from inaccessible, linked or unsafe files."""
    path = root
    pieces = ops.pathkey(key).split('/')
    for i, name in enumerate(pieces):
        path /= name
        try:
            st = path.lstat()
        except FileNotFoundError:
            return None, i == len(pieces) - 1
        if not _ordinary(st):
            raise ValueError('路径含链接、隐藏项或离线文件。')
        if i < len(pieces) - 1 and not stat.S_ISDIR(st.st_mode):
            raise ValueError('上级目录已改变。')
    return ops.on_disk(root, key)[1], True


def _sizes(raw):
    """Prefilter rename candidates by byte length, BOM and line endings."""
    data = raw.removeprefix(_BOM).replace(b'\r\n', b'\n')
    n = len(data)
    return {len(raw), n, n + 3, n + data.count(b'\n'), n + data.count(b'\n') + 3}


def _similarity(a, b):
    # Short snippets need more than a few coincident characters. Long files
    # use line sequences with repeated lines suppressed as matching anchors.
    if min(len(a), len(b)) < 24 or min(len(a),len(b)) < .68 * max(len(a),len(b)):
        return 0
    by_line = max(len(a), len(b)) > 1024
    if by_line:
        a, b = a.splitlines(keepends=True), b.splitlines(keepends=True)
    if len(a) * len(b) > MAX_COMPARE:
        return 0
    matcher = SequenceMatcher(None, a, b, autojunk=True)
    if matcher.quick_ratio() < .68:
        return 0
    score = matcher.ratio()
    if by_line and .68 <= score < .84 and len(b) > len(a) >= 30:
        # An expanded module can retain almost all of its previous body.
        # Require a long stable block plus diverse, substantive matching lines.
        blocks = matcher.get_matching_blocks()
        coverage = sum(k.size for k in blocks) / len(a)
        if coverage >= .84 and max(k.size for k in blocks) >= 20:
            anchors = {line.strip() for k in blocks for line in a[k.a:k.a + k.size]
                       if len(line.strip()) >= 12}
            if len(anchors) >= 16:
                score = coverage
    return min(score, .999)


def _row(old, state, detail, target='', choices=()):
    return dict(path=old, target=target, state=state, detail=detail,
                choices=sorted(set(choices), key=str.casefold))


def _evaluate(f, target, raw, moved):
    key = f['path']
    try:
        rebased = merge(f['original'], f['current'], raw)
    except ValueError as exc:
        return _row(key, 'conflict', str(exc), target, [target])
    if raw == f['original']:
        message = '原文一致，保留副本改动。' if rebased != raw else '原文一致。'
    elif rebased == raw:
        message = '采用磁盘上的最新内容。'
    else:
        message = '已匹配，可合并两边的改动。'
    return _row(key, 'match' if moved else 'changed', message, target, [target])


def _valid_key(key):
    try:
        ops.pathkey(key)
        return True
    except ValueError:
        return False


def _candidates(root, excluded, named, sized):
    """Breadth-first metadata walk. Never traverse junctions or ignored trees."""
    pending = deque([''])
    count = 0
    partial = False
    candidates = []
    while pending:
        prefix = pending.popleft()
        try:
            directory = root / prefix
            if not _ordinary(directory.lstat()) or directory.resolve(strict=True) != directory:
                partial = True
                continue
            with os.scandir(directory) as entries:
                for entry in entries:
                    if count >= MAX_ENTRIES:
                        return candidates, count, True
                    count += 1
                    if entry.name.startswith('.'):
                        continue
                    name = entry.name.casefold()
                    key = prefix + entry.name
                    if entry.is_dir(follow_symlinks=False):
                        if name in _SKIP or not _valid_key(key + '/a.py'):
                            continue
                        if _ordinary(entry.stat(follow_symlinks=False)):
                            pending.append(key + '/')
                        continue
                    suffix = os.path.splitext(name)[1]
                    if (key.casefold() in excluded or suffix not in sized
                            or not _valid_key(key) or not entry.is_file(follow_symlinks=False)):
                        continue
                    st = entry.stat(follow_symlinks=False)
                    if (not _ordinary(st) or st.st_nlink > 1 or st.st_size > ops.LIMIT
                            or (name not in named and st.st_size not in sized[suffix])):
                        continue
                    candidates.append((name not in named, key, name, suffix, st.st_size))
        except OSError:
            partial = True
    return sorted(candidates), count, partial


def _search(root, missing, reserved):
    named, sized = defaultdict(set), defaultdict(lambda:defaultdict(set))
    texts = {}
    for key, f in missing.items():
        path = PurePosixPath(key)
        named[path.name.casefold()].add(key)
        texts[key] = (_text(f['original']), _text(f['current']))
        for size in _sizes(f['original']) | _sizes(f['current']):
            sized[path.suffix.casefold()][size].add(key)
    candidates, count, partial = _candidates(root, reserved, named, sized)
    hits = defaultdict(list)
    total = comparisons = 0
    for num, (_, key, name, suffix, size) in enumerate(candidates):
        if num >= MAX_READS or total + size > MAX_BYTES:
            partial = True
            break
        total += size
        try:
            raw = ops.on_disk(root, key)[1]
            disk = _text(raw)
        except ValueError:
            continue
        except OSError:
            partial = True
            continue
        fingerprint = None
        for old in sorted(named.get(name, set()) | sized[suffix].get(size, set())):
            base, staged = texts[old]
            same_name = old in named.get(name, ())
            if disk in (base, staged) and (same_name or disk.strip()):
                score = 1
            elif same_name:
                if comparisons >= MAX_FUZZY:
                    partial = True
                    break
                comparisons += 1
                score = _similarity(base, disk)
            else:
                continue
            if score >= .68:
                fingerprint = fingerprint or ops.sha(raw)
                hits[old].append((score, key, fingerprint))
    rows, targets = {}, defaultdict(list)
    for old, f in missing.items():
        matches = sorted(hits.get(old, []), reverse=True)
        choices = [key for _, key, _ in matches]
        if not matches:
            rows[old] = _row(old,'missing','未找到可靠匹配，请选择文件。' if not partial else '扫描未完成，请手动选择。')
        elif partial or matches[0][0] < .84 or (len(matches) > 1 and
                (matches[1][0] == 1 or matches[0][0] < 1)):
            rows[old] = _row(old,'ambiguous','扫描未完成，请核对候选文件。' if partial else '无法唯一确定，请选择文件。', choices=choices)
        else:
            target = choices[0]
            targets[target.casefold()].append(old)
            try:
                raw = ops.on_disk(root, target)[1]
                ops.check(ops.sha(raw) == matches[0][2], '候选文件已改变。')
                rows[old] = _evaluate(f, target, raw, True)
            except (ValueError, OSError):
                rows[old] = _row(old,'unsafe','候选文件已改变，请重新检测。')
    for keys in targets.values():
        if len(keys)>1:
            for key in keys:
                rows[key] = _row(key,'ambiguous','多个原文件指向同一目标，请手动核对。',choices=rows[key]['choices'])
    return rows, count, partial


def _pending_moves(root, children, rows, occupied):
    """A not-yet-created file can follow a uniquely relocated sibling folder."""
    parents = defaultdict(set)
    for src, item in rows.items():
        if src not in children:
            dst = PurePosixPath(item['target']).parent if item['state'] == 'match' else None
            parents[PurePosixPath(src).parent].add(dst)
    claimed = occupied | {r['target'].casefold() for r in rows.values() if r['target']}
    for src in children:
        path = PurePosixPath(src)
        dest = parents.get(path.parent, set())
        if len(dest) != 1 or None in dest:
            continue
        new = (next(iter(dest)) / path.name).as_posix()
        if new.casefold() in claimed:
            rows[src] = _row(src, 'new_conflict', '待新建目标已被其他文件占用。')
            continue
        try:
            _, raw = ops.on_disk(root, new, True)
        except (OSError, ValueError):
            rows[src] = _row(src, 'unsafe', '请手动核对新的目标目录。')
            continue
        if raw is not None:
            rows[src] = _row(src, 'new_conflict', '新目录中已有同名文件，不能覆盖。')
            continue
        claimed.add(new.casefold())
        rows[src] = _row(src, 'match', '跟随同目录文件迁移，保留待新建内容。', new, [new])


def scan(root, files):
    """Return suggestions only. Normal operation never walks the project tree."""
    root = Path(root)
    files = list(files)
    ops.check(root.is_absolute() and root != Path(root.anchor) and root.drive.endswith(':')
              and root.is_dir() and root.resolve(strict=True) == root and _ordinary(root.lstat()),
              '请先核对当前项目根目录。')
    reserved = {f['path'].casefold() for f in files}
    ops.check(len(files) <= 100 and len(files) == len(reserved), '授权清单有重复路径或数量过多。')
    rows, missing, children = {}, {}, []
    for f in files:
        key = f['path']
        try:
            raw, parent_ok = _existing(root, key)
            if f['original'] is None:
                if raw is not None:
                    rows[key] = _row(key,'new_conflict','待新建的路径已存在，不能覆盖。')
                elif not parent_ok:
                    children.append(key)
                    rows[key] = _row(key,'missing','待新建文件的目录已移动，请指定新目录。')
            elif raw is None:
                missing[key] = f
            elif raw != f['original']:
                rows[key] = _evaluate(f,key,raw,False)
        except (OSError,ValueError):
            rows[key] = _row(key,'unsafe','无法安全读取该路径，请核对文件和权限。')
    count, partial = 0, False
    if missing:
        located, count, partial = _search(root, missing, reserved)
        rows.update(located)
        if children and not partial:
            _pending_moves(root, children, rows, reserved)
    return dict(rows=[rows[f['path']] for f in files if f['path'] in rows],
                scanned=count, truncated=partial)
