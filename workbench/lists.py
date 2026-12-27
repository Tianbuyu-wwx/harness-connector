# SPDX-License-Identifier: MIT
"""Small local lists. Preserve identifier spelling, source order and line numbers."""
import csv
import hashlib
import io
from pathlib import Path

HEADERS = {"id", "编号", "序号", "标识", "doi", "code", "identifier", "学号", "文献编号"}
MAX_BYTES = 1024 * 1024


def read_file(path):
    p = Path(path)
    if p.suffix.lower() not in {".txt", ".csv", ".tsv"} or not p.is_file():
        raise ValueError("请使用本机 TXT、CSV 或 TSV 文件")
    with p.open("rb") as f:
        data = f.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("每份文件最大 1 MiB，请分批处理")
    return data.decode("utf-8-sig"), hashlib.sha256(data).hexdigest()


def table(text, csv_file=False):
    if len(text) > MAX_BYTES or "\0" in text:
        raise ValueError("请使用 1 MiB 以内的纯文本")
    lines = text.splitlines()
    sep = "\t" if "\t" in text else "," if csv_file else None
    rows = []
    if sep:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True)
        try:
            while True:
                start = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                if any(v.strip() for v in row):
                    rows.append((start, [v.strip() for v in row]))
                if len(rows) > 20000:
                    raise ValueError("每批最多两万行")
        except csv.Error as exc:
            raise ValueError("表格格式有误，请检查引号和分隔符") from exc
    else:
        rows = [(i, [s.strip()]) for i, s in enumerate(lines, 1) if s.strip()]
    if not rows or len(rows) > 20000:
        raise ValueError("每批需有 1 至 20000 行数据")
    width = len(rows[0][1])
    if width > 128 or any(len(r) != width for _, r in rows):
        raise ValueError("各行列数需一致，最多 128 列。空单元格请保留分隔符")
    return rows


def column(rows, index=0, skip=False):
    if index < 0 or index >= len(rows[0][1]):
        raise ValueError("请选择编号所在列")
    data = [(i, r[index]) for i, r in rows[int(skip):] if r[index]]
    if not data or any(len(v) > 500 or "\n" in v or "\r" in v for _, v in data):
        raise ValueError("请选择有数据的列，单个编号限 500 字且不能跨行")
    return data


def combine(batches):
    if not 1 <= len(batches) <= 2:
        raise ValueError("请提供一到两批编号")
    seen = {}
    for j, batch in enumerate(batches):
        for line, value in batch:
            seen.setdefault(value, []).append("AB"[j] + str(line))
    return seen


def report(seen):
    repeated = [v for v, refs in seen.items() if len(refs) > 1]
    count = sum(map(len, seen.values()))
    title = f"共 {count} 条，去重后 {len(seen)} 条，重复编号 {len(repeated)} 个"
    lines = ["重复编号与来源行"] if repeated else ["没有重复编号"]
    lines.extend(v + "    " + "、".join(seen[v]) for v in repeated)
    return title, "\n".join([*lines, "", "去重清单", *seen])


def compare(batches):
    if len(batches)!=2:
        raise ValueError("对比需要两批编号，请粘贴两列或添加两个文件")
    a,b=({v for _,v in batch} for batch in batches)
    groups = [("仅 A",a-b),("仅 B",b-a),("两批都有",a&b)]
    seen = combine(batches)
    title = "  ·  ".join(f"{name} {len(group)}" for name,group in groups)
    lines=[]
    for name, group in groups:
        lines.append(name)
        lines.extend(value+"    "+"、".join(refs) for value,refs in seen.items() if value in group)
        lines.append("")
    return title,"\n".join(lines)
