# SPDX-License-Identifier: GPL-3.0-only
"""Bounded, in-memory N-way merge against one UTF-8 ancestor.

Line offsets and option text are in normalized LF coordinates. Nothing in
this module opens a path, launches a tool, or grants access to a project.
"""
from difflib import SequenceMatcher

_BOM = b'\xef\xbb\xbf'
MAX_BYTES = 256 * 1024
MAX_LINES = 32768
MAX_EDITS = 32768
MAX_WORK = 5_000_000
MAX_VERSIONS = 32
_LIMIT = '改动范围过大，无法可靠地自动合并，请缩小范围或手动合并。'


def _decode(raw):
    if not isinstance(raw, bytes):
        raise ValueError('合并仅支持 UTF-8 文件。')
    if len(raw) > MAX_BYTES:
        raise ValueError('文件超过 256 KiB，请手动合并。')
    try:
        text = raw.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise ValueError('无法读取 UTF-8 文本，请检查文件编码。') from None
    crlf = '\r\n' in text
    if crlf and '\n' in text.replace('\r\n', ''):
        raise ValueError('文件混用多种换行符，请统一换行后再合并。')
    text = text.replace('\r\n', '\n')
    if any(ch < ' ' and ch not in '\t\n' for ch in text):
        raise ValueError('检测到二进制数据或不支持的控制符，请检查文件。')
    if text.count('\n') + int(bool(text) and not text.endswith('\n')) > MAX_LINES:
        raise ValueError(_LIMIT)
    parts = text.split('\n')
    lines = [s + '\n' for s in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _spend(budget, units):
    budget[0] -= units
    if budget[0] < 0:
        raise ValueError(_LIMIT)


class _BoundedMatcher(SequenceMatcher):
    def find_longest_match(self, alo, ahi, blo, bhi):
        # Account for nested searches too, including pathological repetitions.
        _spend(self.budget, (ahi - alo) * (bhi - blo))
        return super().find_longest_match(alo, ahi, blo, bhi)


def _changes(base, side, budget):
    """Emit edits in ancestor coordinates, splitting aligned substitutions."""
    lo, end, stop = 0, len(base), len(side)
    while lo < min(end, stop) and base[lo] == side[lo]:
        lo += 1
    while lo < min(end, stop) and base[end - 1] == side[stop - 1]:
        end -= 1
        stop -= 1
    a, b = base[lo:end], side[lo:stop]
    if len(a) == len(b):
        # Stable line positions avoid arbitrary shifts across repeated lines.
        changed = [i for i in range(len(a)) if a[i] != b[i]]
        if {a[i] for i in changed}.isdisjoint(b[i] for i in changed):
            for i in changed:
                yield lo+i, lo+i+1, (b[i],)
            return
    matcher = _BoundedMatcher(None, a, b, autojunk=False)
    matcher.budget = budget
    for tag, i, j, u, v in matcher.get_opcodes():
        if tag == 'equal':
            continue
        if tag == 'replace' and j-i == v-u:
            for offset in range(j-i):
                yield lo+i+offset, lo+i+offset+1, (b[u+offset],)
        else:
            yield lo+i, lo+j, tuple(b[u:v])


def _bounds(base, start, end, added, budget):
    """Expand ambiguous deletions/insertions over repeated lines or runs.

    Keep the actual edit separately. If a second source edits any occurrence
    in that run, present its entire affected region instead of guessing.
    """
    left, right = start, end
    if not added or start == end:
        run = added or base[start:end]
        while left and base[left-1] == run[(left-start-1) % len(run)]:
            left -= 1
        while right < len(base) and base[right] == run[(right-end) % len(run)]:
            right += 1
        _spend(budget, start-left + right-end)
    return left, right


def _regions(edits):
    """Intersecting spans form one choice. Boundary inserts remain separate
    except where a missing final newline would concatenate unrelated lines.
    """
    group = []
    unfinished = False
    for left, right, start, end, source, added in sorted(edits):
        if group and (left > hi or (left == hi and not unfinished
                                    and not (lo == hi == right))):
            yield lo, hi, group
            group = []
            unfinished = False
        if not group:
            lo, hi = left, right
        hi = max(hi, right)
        group.append((start, end, source, added))
        if added and not added[-1].endswith('\n'):
            unfinished = True
    if group:
        yield lo, hi, group


def _options(base, start, end, group):
    # Compare complete projections, including unchanged context for partially
    # overlapping changes. A source absent from this interval is not an option.
    by_source = {}
    for a, b, source, added in sorted(group):
        by_source.setdefault(source, []).append((a, b, added))
    original = ''.join(base[start:end])
    by_text = {}
    for source in sorted(by_source):
        parts = []
        cursor = start
        for a, b, added in by_source[source]:
            if a < cursor:
                raise ValueError('同一来源的修改位置不明确，请手动合并。')
            parts.extend(base[cursor:a])
            parts.extend(added)
            cursor = b
        parts.extend(base[cursor:end])
        text = ''.join(parts)
        if text != original:
            by_text.setdefault(text, []).append(source)
    return by_text


def _blocks(base, edits):
    # Adjacent lines with the same set of competing versions make one block.
    # Keep insertions as independent, zero-width decisions.
    previous = None
    for start, end, group in _regions(edits):
        options = _options(base, start, end, group)
        if not options:
            continue
        signature = tuple(tuple(ids) for ids in options.values())
        if (previous and previous[1] == start and previous[0] != start
                and start != end and previous[2] == signature):
            previous[1] = end
            for parts, text in zip(previous[3], options):
                parts.append(text)
            continue
        if previous:
            yield previous
        previous = [start, end, signature, [[text] for text in options]]
    if previous:
        yield previous


def plan(base: bytes, versions: dict[str, bytes]) -> dict:
    """Compute a conflict preview without selecting any competing source."""
    if not isinstance(versions, dict) or len(versions) > MAX_VERSIONS:
        raise ValueError('请提供不超过 32 个来源的文本版本。')
    ancestor = _decode(base)
    names = list(versions)
    budget = [MAX_WORK]
    edits = []
    for idx, (name, raw) in enumerate(versions.items()):
        if not isinstance(name, str) or not name:
            raise ValueError('版本来源标识无效。')
        side = _decode(raw)
        for a, b, added in _changes(ancestor, side, budget):
            if len(edits) >= MAX_EDITS:
                raise ValueError(_LIMIT)
            left, right = _bounds(ancestor, a, b, added, budget)
            edits.append((left, right, a, b, idx, added))

    conflicts, pieces = [], []
    cursor = automatic = 0
    for start, end, signature, parts in _blocks(ancestor, edits):
        pieces.append(''.join(ancestor[cursor:start]))
        if len(parts) == 1:
            pieces.append(''.join(parts[0]))
            automatic += 1
        else:
            cid = len(conflicts)
            choices = [dict(sources=[names[i] for i in ids], text=''.join(chunk))
                       for ids, chunk in zip(signature, parts)]
            conflicts.append(dict(id=cid, start=start, end=end,
                                  base=''.join(ancestor[start:end]), options=choices))
            pieces.append(cid)
        cursor = end
    pieces.append(''.join(ancestor[cursor:]))
    target = versions.get('target', base or next(iter(versions.values()), base))
    line_style = target if b'\n' in target else base
    return dict(conflicts=conflicts, automatic=automatic, _pieces=pieces,
                _bom=target.startswith(_BOM), _crlf=b'\r\n' in line_style)


def render(plan: dict, choices: dict[int, str]) -> bytes:
    """Resolve every conflict explicitly, then restore the destination format."""
    conflicts = plan['conflicts']
    if (not isinstance(choices, dict) or any(type(k) is not int for k in choices)
            or set(choices) != {c['id'] for c in conflicts}):
        raise ValueError('请为每处冲突选择一个有效版本。')
    selected = {}
    for c in conflicts:
        source = choices[c['id']]
        for option in c['options']:
            if isinstance(source, str) and source in option['sources']:
                selected[c['id']] = option['text']
                break
        else:
            raise ValueError('所选来源不属于此处冲突，请重新选择。')
    parts = []
    for piece in plan['_pieces']:
        text = selected[piece] if isinstance(piece, int) else piece
        if not text:
            continue
        if parts and not parts[-1].endswith('\n'):
            raise ValueError('相邻修改可能拼接两行，请检查末尾换行。')
        parts.append(text)
    text = ''.join(parts)
    if plan['_crlf']:
        text = text.replace('\n', '\r\n')
    raw = (_BOM if plan['_bom'] else b'') + text.encode('utf-8')
    if len(raw) > MAX_BYTES:
        raise ValueError('合并结果超过 256 KiB，请拆分或手动合并。')
    return raw
