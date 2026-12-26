"""Local actions. Only the local CLI can create an approval; MCP accepts a name only."""
from datetime import datetime, timezone
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler

from .shared import HOME, HIDDEN, Stop, clean, digest, encode, file_hash, require

MAX_ITEM = 32 * 1024 * 1024


def recipe(name):
    require(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_-]{0,47}", name), "指定已登记的配方名")
    return HOME / "approved" / (name + ".json")


def url_ok(url):
    u = urlsplit(url)
    return (u.scheme == "https" and u.hostname and u.username is None and not u.password
            and u.port in (None, 443) and not u.fragment and not u.query and not re.search(r"\s", url))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def download(items, progress, cancelled, opener=None):
    folder = HOME / "artifacts"
    folder.mkdir(exist_ok=True, parents=True)
    opener = opener or build_opener(NoRedirect)
    manifest = []
    for i, item in enumerate(items):
        cancelled()
        progress(f"正在下载 {i+1}/{len(items)}")
        url, kind = item["url"], item["type"]
        ref = digest(url.encode())
        dest = folder / (ref + "." + kind)
        sidecar = dest.with_suffix(".sha256")
        try:
            if (dest.is_file() and sidecar.is_file() and
                    file_hash(dest) == sidecar.read_text("ascii") and
                    (not item.get("sha256") or file_hash(dest) == item["sha256"])):
                state = "cached"
            else:
                with opener.open(url, timeout=15) as res:
                    require(res.status == 200 and res.geturl() == url, "来源不匹配")
                    payload = bytearray()
                    while True:
                        cancelled()
                        chunk = res.read(65536)
                        if not chunk:
                            break
                        payload.extend(chunk)
                        require(len(payload) <= MAX_ITEM, "超过文件大小限制")
                    size = res.headers.get("Content-Length")
                    require(payload and (size is None or int(size) == len(payload)), "文件传输不完整")
                    if kind == "pdf":
                        require(payload.startswith(b"%PDF-") and b"%%EOF" in payload[-2048:], "PDF 格式不匹配")
                    elif kind == "json":
                        json.loads(payload)
                    else:
                        require(b"\0" not in payload and not payload.lstrip().startswith(b"<"), "表格格式不匹配")
                        require("," in payload.decode("utf-8-sig").splitlines()[0], "CSV 无表头")
                    sha = digest(payload)
                    require(not item.get("sha256") or sha == item["sha256"], "摘要不符")
                    cancelled()
                    tmp = dest.with_suffix(".part")
                    tmp.write_bytes(payload)
                    tmp.replace(dest)
                    sidecar.write_text(sha, "ascii")
                    state = "saved"
            row = {"source": url, "state": state, "file": dest.name, "bytes": dest.stat().st_size,
                   "sha256": file_hash(dest)}
        except (OSError, ValueError, Stop) as error:
            cancelled()
            row = {"source": url, "state": "failed",
                   "reason": str(error) if isinstance(error, Stop) else "来源不可用或文件不完整"}
        manifest.append(row)
        if i + 1 < len(items):
            time.sleep(1)
    good = sum(x["state"] != "failed" for x in manifest)
    return {"executor": "local_download", "items": manifest, "blocked": good != len(items),
            "answer": f"已核验 {good}/{len(items)} 个文件", "model_requested": None}


def process(pid, observe=None, timeout=86400):
    require(os.name == "nt" and type(pid) is int and 0 < pid < 2**32, "仅支持 Windows 进程")
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.OpenProcess.restype = wintypes.HANDLE
    h = wintypes.HANDLE(k.OpenProcess(0x100000 | 0x1000, False, pid))
    require(h, "无法读取指定进程")
    try:
        times = [ctypes.c_uint64() for _ in range(4)]
        require(k.GetProcessTimes(h, *(ctypes.byref(t) for t in times)), "无法确认进程身份")
        birth = times[0].value
        if observe is None:
            return birth
        expected, cancelled = observe
        require(birth == expected, "进程身份已变化，未接续")
        deadline = time.monotonic() + timeout
        while True:
            cancelled()
            status = k.WaitForSingleObject(h, 2000)
            if status == 0:
                break
            require(status == 258 and time.monotonic() < deadline, "停止等待，外部作业未终止")
        code = wintypes.DWORD()
        require(k.GetExitCodeProcess(h, ctypes.byref(code)), "退出状态未知")
        return code.value
    finally:
        k.CloseHandle(h)


def allow(name, kind, options, seconds):
    target = recipe(name)
    target.parent.mkdir(exist_ok=True, parents=True)
    require(1 <= seconds <= 604800, "有效期为 1 秒至 7 天")
    spec = {"kind": kind, "expires": int(time.time()) + seconds}
    if kind == "watch":
        pid = int(options[0])
        spec.update(pid=pid, birth=process(pid))
    elif kind == "run":
        script = Path(options[0]).resolve(strict=True)
        require(script.suffix.lower() == ".py" and script.is_file(), "只登记受信任的 Python 脚本")
        spec.update(script=str(script), sha256=file_hash(script), args=options[1:],
                    interpreter=sys.executable)
    elif kind == "download":
        items = json.loads(Path(options[0]).read_text("utf-8-sig"))
        require(isinstance(items, list) and 1 <= len(items) <= 30, "每批限 1 至 30 项")
        for item in items:
            require(isinstance(item, dict) and item.get("type") in ("pdf", "json", "csv")
                    and url_ok(clean(item.get("url"), 600)), "只支持已确认的 HTTPS 公开直链与指定文件类型")
            require(not item.get("sha256") or re.fullmatch("[a-f0-9]{64}", item["sha256"]), "无效摘要")
        spec["items"] = items
    else:
        raise Stop("未知执行类型")
    with target.open("x", encoding="utf-8") as out:
        out.write(encode(spec))
    return {"approved": name, "kind": kind, "expires": spec["expires"]}


def approval(name, kind):
    path = recipe(name)
    require(path.is_file(), "请先在本机登记获准的执行配方")
    raw = path.read_bytes()
    spec = json.loads(raw)
    require(spec["kind"] == kind and spec["expires"] > time.time(), "配方类型不符或已过期")
    if kind == "run":
        require(file_hash(Path(spec["script"])) == spec["sha256"], "脚本已更改，请重新批准")
    return spec, digest(raw)


def approved_actions():
    """List only active names, types and expiry. Never disclose arguments or targets."""
    items = []
    for path in sorted((HOME / "approved").glob("*.json")):
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 100000:
                continue
            name = path.stem
            if recipe(name) != path:
                continue
            data = json.loads(path.read_bytes())
            kind, expiry = data["kind"], data["expires"]
            if kind in ("download", "watch", "run") and type(expiry) is int and expiry > time.time():
                items.append({"name": name, "kind": kind, "expires": expiry})
        except (KeyError, TypeError, ValueError, OSError, Stop):
            continue
    return items


def stop_owned(p):
    if p.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill.exe", "/PID", str(p.pid), "/T", "/F"], capture_output=True,
                       creationflags=HIDDEN, timeout=10)
    if p.poll() is None:
        p.kill()
    p.wait(timeout=10)


def run_child(argv, data, cwd, cancelled, timeout, agent=False):
    # Bound memory and avoid a pipe deadlock even if a test writes a large log.
    with tempfile.TemporaryFile() as inp, tempfile.TemporaryFile() as out:
        inp.write(data.encode())
        inp.seek(0)
        p = subprocess.Popen(argv, cwd=cwd, stdin=inp, stdout=out, creationflags=HIDDEN,
                             stderr=subprocess.DEVNULL if agent else subprocess.STDOUT)
        start = time.monotonic()
        try:
            while True:
                cancelled()
                require(time.monotonic() - start < timeout, "本次执行已超时，未自动重试")
                try:
                    code = p.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            stop_owned(p)
        size = out.tell()
        out.seek(max(0, size - (90000 if agent else 6000)))
        output = out.read().decode("utf-8", "replace")
        if agent:
            require(code == 0, "执行端返回错误，请检查运行环境和用量")
            return output
        return code, output, size > 6000


def execute(spec, progress, cancelled):
    kind = spec["kind"]
    if kind == "download":
        return download(spec["items"], progress, cancelled)
    duration = max(1, spec["expires"] - time.time())
    if kind == "watch":
        progress("静默等待外部作业，取消只结束监测")
        code = process(spec["pid"], (spec["birth"], cancelled), duration)
        return {"answer": f"外部作业已退出 · {code}", "exit": code, "blocked": code != 0,
                "executor": "local_watch", "model_requested": None}
    progress("正在执行已批准的脚本")
    script = Path(spec["script"])
    code, tail, cut = run_child([spec["interpreter"], "-B", "-X", "utf8", str(script), *spec["args"]],
                                "", script.parent, cancelled, duration)
    from .shared import PRIVATE
    return {"executor": "local_python", "exit": code, "script_sha256": spec["sha256"],
            "answer": f"命令退出码 {code}，测试结论需复核", "log_tail": PRIVATE.sub("[redacted]", tail),
            "truncated": cut, "blocked": code != 0, "model_requested": None}
