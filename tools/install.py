"""Register the extracted, user-owned installation. No elevation or secrets required."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib

ROOT = Path(__file__).resolve().parents[1]
NAME = "harness_connector"
SKILL = "codex-harness-routing"


def replace(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(data)
        temp = Path(stream.name)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def workbench_entry(client):
    sys.path[:0] = [str(ROOT / "workbench"), str(ROOT)]
    from peers import ENDS
    if client not in ENDS:
        raise ValueError("Unknown mailbox. Choose " + ", ".join(ENDS))
    return dict(command=str(Path(sys.executable).resolve()),
                args=["-I", "-B", "-X", "utf8", str(ROOT / "workbench/center.py"), "--client", client, "serve"])


def register(home, endpoint=None):
    home = Path(home)
    config = home / "config.toml"
    old = config.read_bytes() if config.exists() else b""
    doc = tomllib.loads(old.decode("utf-8-sig"))
    command = str(Path(sys.executable).resolve())
    args = ["-I", "-B", "-X", "utf8", str(ROOT / "hc.py"), "serve"]
    def check():
        probe = [command, *args[:-1]]
        if endpoint is not None:
            update = subprocess.run([*probe, "endpoint", endpoint], capture_output=True, timeout=15)
            if update.returncode:
                raise RuntimeError("Cannot switch endpoints. Finish pending model requests first.")
        test = subprocess.run([*probe, "connector_status"], capture_output=True, timeout=15)
        if test.returncode or not json.loads(test.stdout).get("version"):
            raise RuntimeError("core self-check failed")
    start = "# BEGIN managed harness_connector"
    end = "# END managed harness_connector"
    peer = workbench_entry("codex")
    section = "\n".join([start, "[mcp_servers.harness_connector]",
                         "command = " + json.dumps(command, ensure_ascii=False),
                         "args = " + json.dumps(args, ensure_ascii=False),
                         "startup_timeout_sec = 15", "[mcp_servers.harness_workbench]",
                         "command = " + json.dumps(peer["command"], ensure_ascii=False),
                         "args = " + json.dumps(peer["args"], ensure_ascii=False),
                         "startup_timeout_sec = 15", end])
    text = old.decode("utf-8-sig")
    if start in text:
        if text.count(start) != 1 or text.count(end) != 1 or text.index(end) <= text.index(start):
            raise RuntimeError("invalid registration markers")
        text = text[:text.index(start)] + section + text[text.index(end)+len(end):]
    elif {NAME, "harness_workbench"}.intersection(doc.get("mcp_servers", {})):
        raise RuntimeError("existing unmanaged connector configuration")
    else:
        text = text.rstrip() + "\n\n" + section + "\n"
    proposed = tomllib.loads(text)
    if proposed["mcp_servers"][NAME]["args"] != args:
        raise RuntimeError("configuration self-check failed")
    dest = home / "skills" / SKILL / "SKILL.md"
    src = ROOT / "skills" / SKILL / "SKILL.md"
    if dest.exists() and start not in old.decode("utf-8-sig") and dest.read_bytes() != src.read_bytes():
        raise RuntimeError("existing unmanaged skill")
    check()
    changed = old != text.encode() or not dest.exists() or dest.read_bytes() != src.read_bytes()
    if not changed:
        return "already registered"
    backup = home / "backups" / ("harness-connector-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    backup.mkdir(parents=True)
    if old:
        shutil.copy2(config, backup / "config.toml")
    if dest.exists():
        shutil.copy2(dest, backup / "SKILL.md")
    if (config.read_bytes() if config.exists() else b"") != old:
        raise RuntimeError("configuration changed during setup")
    replace(dest, src.read_bytes())
    try:
        replace(config, text.encode())
    except BaseException:
        if (backup / "SKILL.md").exists():
            replace(dest, (backup / "SKILL.md").read_bytes())
        else:
            dest.unlink(missing_ok=True)
        raise
    return "registered; reconnect Codex to load new MCP tools"


def shortcut():
    app = ROOT / "desktop/workbench.py"
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    if os.name != "nt" or not pythonw.is_file() or not app.is_file():
        raise RuntimeError("Windows desktop package and pythonw are required")
    subprocess.run([sys.executable, "-I", "-B", "-c", "import win32job, psutil, qfluentwidgets"], check=True)
    code = """
$ErrorActionPreference = 'Stop'
$ws = New-Object -ComObject WScript.Shell
$path = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '三端工作台.lnk'
$link = $ws.CreateShortcut($path)
if ((Test-Path -LiteralPath $path) -and $link.Description -ne 'Harness Connector') {throw 'Existing unmanaged shortcut'}
$link.Description = 'Harness Connector'
$link.TargetPath = $env:HC_GUI_PY
$link.Arguments = '-I -B -X utf8 "' + $env:HC_GUI_APP + '"'
$link.WorkingDirectory = Split-Path -Parent $env:HC_GUI_APP
$link.Save()
"""
    subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", code], check=True,
                   env={**os.environ, "HC_GUI_PY": str(pythonw), "HC_GUI_APP": str(app)})


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--standalone", action="store_true", help="Skip Codex registration")
    cli.add_argument("--client", help="Print one stdio MCP entry and exit without registering")
    cli.add_argument("--desktop", action="store_true")
    cli.add_argument("--endpoint", choices=("auto", "hermes", "dsh", "local"))
    cli.add_argument("--codex-home", type=Path, default=Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")))
    options = cli.parse_args()
    if options.client:
        print(json.dumps({"mcpServers": {"harness_workbench": workbench_entry(options.client)}}, indent=2))
        sys.exit()
    if options.standalone:
        if options.endpoint:
            cli.error("--endpoint configures the optional Codex integration")
        print("Standalone mode. Run tools/install.py --client hermes or --client dsh for stdio settings.")
    else:
        print(register(options.codex_home, options.endpoint))
    if options.desktop:
        shortcut()
