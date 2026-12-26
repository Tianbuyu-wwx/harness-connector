"""Shared invariants. All state lives outside the application directory."""
from pathlib import Path
import hashlib
import json
import os
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
LOCAL = Path.home() / "AppData/Local"
HOME = Path(os.environ.get("HC_HOME") or
            (LOCAL / "HarnessConnector" if os.name == "nt" else Path.home() / ".harness-connector")).resolve()
HIDDEN = 0x08000000 if sys.platform == "win32" else 0
AGENTS = {"research": "hermes", "code": "dsh"}
KINDS = (*AGENTS, "download", "run", "watch", "demo")
PRIVATE = re.compile(
    r"(?i)(?:[-]{5}BEGIN [^\n]*PRIVATE KEY|\b(?:sk[-_]|oc_sk_|gh[pousr]_|github_pat_)[\w-]{12,}"
    r"|(?:bearer\s+|(?:api[_-]?key|password|access[_-]?token|authorization)\s*[:=]\s*)\S{5,}"
    r"|[a-z]:[\\/]users[\\/][^\\/\s]+|/(?:home|Users)/[^/\s]+/)"
)


class Stop(Exception):
    """Only safe, public messages belong here."""


def require(ok, message):
    if not ok:
        raise Stop(message)


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def clean(value, limit):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit, "文本为空或过长")
    require(not PRIVATE.search(value) and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", value),
            "请去掉敏感字段、个人路径或控制字符")
    return value.strip()


def digest(content):
    return hashlib.sha256(content).hexdigest()


def file_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def python(*args):
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    return [str(exe), "-I", "-B", "-X", "utf8", str(ROOT / "hc.py"), *args]
