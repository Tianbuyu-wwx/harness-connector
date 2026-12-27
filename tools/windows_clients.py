# SPDX-License-Identifier: MIT
"""Current-user stdio registration for the Windows desktop distribution."""
import json
import os
from pathlib import Path
import shutil
import sys
import tomllib
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "workbench"), str(ROOT / "tools")]
from install import replace
from app_icons import desktop_exe
from connector.shared import HOME

SERVER = "harness_workbench"
CORE = "harness_connector"
PLUGIN = "mcp-harness-workbench"
PROFILES = ("codex", "hermes", "desktop", "acp")
LABELS = {"codex": "Codex", "hermes": "Hermes", "desktop": "DSH", "acp": "DSH ACP"}


def profiles():
    user = Path.home()
    local = Path(os.getenv("LOCALAPPDATA") or user / "AppData/Local")
    codex = Path(os.getenv("CODEX_HOME") or user / ".codex")
    hermes = Path(os.getenv("HERMES_HOME") or local / ("hermes" + os.getenv("HERMES_DATA_DIR_SUFFIX", "")))
    dsh = Path(os.getenv("DSH_HOME") or user / ".dsh") / "profiles"
    return {"codex": codex / "config.toml", "hermes": hermes / "config.yaml",
            **{k: dsh / k / "cordis.patch.yml" for k in ("desktop", "acp")}}


def detect(paths):
    evidence = {
        "codex": paths["codex"].is_file() or (paths["codex"].parent / "auth.json").is_file(),
        "hermes": paths["hermes"].is_file() or (paths["hermes"].parent / "hermes-agent/run_agent.py").is_file(),
        "dsh": any(paths[k].is_file() or (paths[k].parent / "cordis.yml").is_file() for k in ("desktop", "acp"))
    }
    return {k for k, present in evidence.items() if present or shutil.which(k) or desktop_exe(k)}


def entry(key):
    peer = key if key in ("hermes", "codex") else "dsh"
    py = Path(sys.executable).with_name("python.exe") if os.name == "nt" else Path(sys.executable)
    args = ["-I", "-B", "-X", "utf8"]
    w = dict(command=str(py), args=[*args, str(ROOT / "workbench/center.py"), "--client", peer, "serve"])
    if peer == "codex":
        core = dict(command=str(py), args=[*args, str(ROOT / "hc.py"), "serve"])
        return {CORE: dict(core, startup_timeout_sec=15), SERVER: dict(w, startup_timeout_sec=15)}
    if peer == "hermes":
        return {SERVER: dict(w, enabled=True)}
    item = dict(id=PLUGIN, name="@deepseek-ai/dsh-mcp-client",
                config=dict(serverName=SERVER, transport="stdio", **w, failOnStartupError=False))
    return {"insert": [item]}


class Conflict(ValueError):
    pass


def require(ok):
    if not ok:
        raise Conflict()


def yaml_doc(text):
    import yaml

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            pairs = super().construct_mapping(node, deep)
            require(len(pairs) == len(node.value))
            return pairs

    # Reject references and multi-document files rather than changing shared nodes.
    require(not any(isinstance(tok, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken))
                    for tok in yaml.scan(text)))
    node = yaml.compose(text, Loader=Loader)
    return yaml.load(text, Loader=Loader), node


def parse(key, text):
    return tomllib.loads(text) if key == "codex" else yaml_doc(text)[0]


def insert(key, text):
    """Return a single reversible splice. Leave the rest of the file byte-for-byte intact."""
    data = entry(key)
    nl = "\r\n" if "\r\n" in text else "\n"
    def lines(pos, body):
        start = nl if pos and text[pos-1] != "\n" else ""
        end = nl if pos < len(text) or not pos or text.endswith("\n") else ""
        return pos, "", start + nl.join(body) + end

    if key == "codex":
        doc = parse(key, text)
        table = doc.setdefault("mcp_servers", {})
        require(isinstance(table, dict) and not set(data).intersection(table))
        table.update(data)
        body = ["# BEGIN Harness Connector Windows"]
        for name, fields in data.items():
            body.append("[mcp_servers." + name + "]")
            body.extend(k + " = " + json.dumps(v, ensure_ascii=False) for k, v in fields.items())
        body.append("# END Harness Connector Windows")
        change = lines(len(text), body)
    else:
        doc, root = yaml_doc(text)
        hermes = key == "hermes"
        if root is None:
            doc = {} if hermes else []
        require(isinstance(doc, dict if hermes else list))
        target = root
        render = json.dumps(data, ensure_ascii=False)
        if hermes:
            if "mcp_servers" in doc:
                target = next(v for k, v in root.value if k.value == "mcp_servers")
            else:
                target = None
            if doc.get("mcp_servers") is None:
                doc["mcp_servers"] = {}
            servers = doc["mcp_servers"]
            require(isinstance(servers, dict) and SERVER not in servers)
            servers.update(data)
            if target is None:
                render = json.dumps({"mcp_servers": data}, ensure_ascii=False)
                target = root
        else:
            for patch in doc:
                require(isinstance(patch, dict))
                for plugin in patch.get("insert", []):
                    require(plugin.get("id") != PLUGIN and
                            (plugin.get("config") or {}).get("serverName") != SERVER)
            doc.append(data)
        if target and target.id == "scalar":
            require(target.tag.endswith(":null"))
            change = target.start_mark.index, text[target.start_mark.index:target.end_mark.index], " " + render
        elif target and target.flow_style:
            # Insert at the beginning, including for {} and [] with comments or a trailing comma.
            inner = render[1:-1] if hermes else render
            if hermes or not target.value:
                change = target.start_mark.index + 1, "", inner + (", " if target.value else "")
            else:
                change = target.end_mark.index - 1, "", ("" if text[:target.end_mark.index-1].rstrip().endswith(",") else ", ") + inner
        else:
            pos = target.end_mark.index if target else len(text)
            if pos < len(text):
                pos = text.rfind("\n", 0, pos) + 1
            indent = " " * (target.start_mark.column if target else 0)
            payload = indent + (render[1:-1] if hermes else "- " + render)
            change = lines(pos, ["# BEGIN Harness Connector Windows", payload, "# END Harness Connector Windows"])
    pos, before, after = change
    require(parse(key, splice(text, pos, before, after)) == doc)
    return change


def splice(text, pos, before, after):
    require(text[pos:pos+len(before)] == before)
    return text[:pos] + after + text[pos+len(before):]


def safe_path(path):
    require(path.is_absolute() and ".." not in path.parts and not str(path).startswith("\\\\"))
    require(not path.is_symlink() and path.resolve() == path)
    if path.exists():
        stat = path.stat()
        require(path.is_file() and stat.st_nlink == 1 and stat.st_size <= 4 * 1024 * 1024)


def read(path):
    safe_path(path)
    return path.read_bytes() if path.exists() else None


def legacy(key, text):
    """Recognize only the previous official, delimited profile shape."""
    marker = "managed harness_connector" if key == "codex" else "harness-workbench"
    start, end = "# BEGIN " + marker, "# END " + marker
    if text.count(start) != 1 or text.count(end) != 1:
        return
    a, b = text.index(start), text.index(end) + len(end)
    require(b > a and (a == 0 or text[a-1] == "\n") and not text[b:].split("\n")[0].strip())
    previous = text[a:b]
    doc = parse(key, previous)
    if key == "codex":
        require(set(doc) == {"mcp_servers"})
        old = doc["mcp_servers"]
    elif key == "hermes":
        old = doc
    else:
        require(len(doc) == 1 and len(doc[0]["insert"]) == 1)
        item = doc[0]["insert"][0]
        require(item["id"] == PLUGIN and item["name"] == "@deepseek-ai/dsh-mcp-client")
        old = {SERVER: item["config"]}
    wanted = entry(key)
    if key not in ("codex", "hermes"):
        wanted = {SERVER: wanted["insert"][0]["config"]}
    require(old.keys() == wanted.keys())
    for name, cfg in old.items():
        args = cfg["args"]
        require(Path(cfg["command"]).name.lower() == "python.exe" and
                Path(args[4]).name == ("hc.py" if name == CORE else "center.py"))
        require({**cfg, "command": wanted[name]["command"],
                 "args": [*args[:4], wanted[name]["args"][4], *args[5:]]} == wanted[name])
    # Retain the old block for uninstall, including any original line endings.
    nl = "\r\n" if "\r\n" in previous else "\n"
    if key == "codex":
        block = insert(key, "")[2].rstrip().replace("\n", nl)
    else:
        body = ("  " + json.dumps(wanted, ensure_ascii=False)[1:-1] if key == "hermes" else
                "- " + json.dumps(entry(key), ensure_ascii=False))
        block = nl.join(["# BEGIN Harness Connector Windows", body, "# END Harness Connector Windows"])
    doc = parse(key, text)
    if key in ("codex", "hermes"):
        doc["mcp_servers"].update(wanted)
    else:
        i, = [i for i, patch in enumerate(doc) if patch == parse(key, previous)[0]]
        doc[i] = entry(key)
    require(parse(key, splice(text, a, previous, block)) == doc)
    return a, previous, block


def configure(key, path, state, remove=False):
    """Ledger contains the managed fragment only. Never restore a full stale config."""
    ledger = state / (key + ".json")
    raw = read(ledger)
    if remove and not raw:
        return "absent"
    original = read(path)
    text = (original or b"").decode("utf-8-sig")
    prefix = b"\xef\xbb\xbf" if (original or b"").startswith(b"\xef\xbb\xbf") else b""
    existed = original is not None
    if raw:
        rec = json.loads(raw)
        require(Path(rec["profile"]) == path)
        before, after = rec["before"], rec["after"]
        if text.count(after) == 1:
            base = text.replace(after, before, 1)
            parse(key, base)
            if remove:
                updated = base
                existed = rec["existed"]
            else:
                # An upgrade at the same install location needs no change.
                doc = parse(key, text)
                if key in ("codex", "hermes"):
                    require(all(doc["mcp_servers"].get(k) == v for k, v in entry(key).items()))
                else:
                    require(entry(key) in doc)
                return "ready"
        elif remove:
            raise Conflict()
        else:
            # Missing block can be repaired only if the name is still free.
            raw = None
    elif remove:
        return "absent"
    if not raw:
        change = legacy(key, text) or insert(key, text)
        pos, before, after = change
        updated = splice(text, pos, before, after)
        require(updated.count(after) == 1)
    data = prefix + updated.encode("utf8")
    if data == original:
        return "ready"
    if original is not None:
        backup = state / "backups" / (key + "-" + uuid.uuid4().hex + ".bak")
        replace(backup, original)
    require(read(path) == original)
    if remove:
        if not existed and not data:
            path.unlink()
        else:
            replace(path, data)
        ledger.unlink()
        return "removed"
    record = dict(profile=str(path), before=before, after=after, existed=existed)
    old = read(ledger)
    replace(ledger, json.dumps(record).encode())
    try:
        require(read(path) == original)
        replace(path, data)
    except BaseException:
        if old is None:
            ledger.unlink()
        else:
            replace(ledger, old)
        raise
    return "ready"


def sync(remove=False):
    paths = profiles()
    state = HOME / "registration"
    found = set() if remove else detect(paths)
    report = {}
    for key, path in paths.items():
        if not remove and ("dsh" if key in ("desktop", "acp") else key) not in found:
            report[key] = "absent"
            continue
        try:
            report[key] = configure(key, path, state, remove)
        except (Conflict, KeyError, IndexError, StopIteration, TypeError, AttributeError):
            report[key] = "conflict"
        except OSError:
            report[key] = "locked"
        except Exception:
            # A parser error can echo the user's private configuration. Never log it.
            report[key] = "invalid"
    if remove and (state/"oc-opencode.json").is_file():
        try:
            import connections
            record=json.loads(read(state/"oc-opencode.json"))
            if record["entry"]==connections.entry("opencode"):
                connections.change("opencode",Path(record["path"]),True,state)
        except Exception:
            # Locally changed fragments remain for manual review.
            report["opencode"]="conflict"
    replace(state / "status.json", json.dumps(report).encode())
    return report


def summary(report):
    labels = {"absent": "未检测到", "ready": "已配置", "removed": "已移除",
              "conflict": "配置冲突，已保留原文件", "invalid": "无法解析，已跳过",
              "locked": "无法写入，请检查文件权限"}
    lines = [LABELS[k] + "  ·  " + labels[v] for k, v in report.items()]
    lines += ["", "重新打开已配置的客户端即可加载。", "以后安装新客户端，可从开始菜单运行「重新连接」。"]
    return "\n".join(lines)


if __name__ == "__main__":
    import ctypes
    mode, = sys.argv[1:]
    require(mode in ("install", "repair", "remove"))
    report = sync(mode == "remove")
    if mode == "repair":
        ctypes.windll.user32.MessageBoxW(None, summary(report), "Harness Connector", 64)
    if sys.stdout:
        print(json.dumps(report))
