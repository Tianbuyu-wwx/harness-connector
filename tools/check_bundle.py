"""Exercise an extracted build without the checkout, credentials or an installed profile."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import zipfile

out = Path(__file__).resolve().parents[1] / "dist"


def check_entry(root, profile, env, expected):
    """Verify file identity even if the temporary directory has a Windows short name."""
    config = (profile / "config.toml").read_bytes()
    entry = tomllib.loads(config.decode("utf8"))["mcp_servers"]["harness_connector"]
    args = entry["args"]
    assert args[-1] == "serve" and Path(args[-2]).is_absolute()
    assert Path(args[-2]).samefile(root / "hc.py"), "registered core differs from the extracted file"
    requests = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/call", "params": {"name": "connector_status", "arguments": {}}},
    ]
    raw = "".join(json.dumps({"jsonrpc": "2.0", **msg}) + "\n" for msg in requests)
    result = subprocess.run([entry["command"], *args], cwd=profile, env=env, input=raw,
                            encoding="utf8", capture_output=True, check=True, timeout=30)
    init, reply = [json.loads(line)["result"] for line in result.stdout.splitlines()]
    assert init["serverInfo"]["version"] == expected
    status = json.loads(reply["content"][0]["text"])
    assert status["version"] == expected and status["endpoint"] == "hermes"
    assert not status["worker"] and not status["tasks"]
    peer = tomllib.loads(config.decode("utf8"))["mcp_servers"]["harness_workbench"]
    assert Path(peer["args"][-4]).samefile(root / "workbench/center.py")
    assert peer["args"][-3:] == ["--client", "codex", "serve"]
    return config


def check():
    with tempfile.TemporaryDirectory(prefix="connector clean ") as stage:
        root = Path(stage)
        env = {**os.environ, "HC_HOME": str(root / "state")}
        env.pop("OPENCODE_GO_API_KEY", None)
        files = set()
        rows = (out / "SHA256SUMS").read_text("ascii").splitlines()
        rows = [row for row in rows if row.endswith(".zip")]
        assert len(rows) == 2
        for row in rows:
            checksum, name = row.split("  ")
            assert Path(name).name == name
            path = out / name
            assert hashlib.sha256(path.read_bytes()).hexdigest() == checksum
            with zipfile.ZipFile(path) as z:
                assert z.testzip() is None
                for member in z.namelist():
                    assert (root / member).resolve().is_relative_to(root.resolve()) and member not in files
                    assert member.startswith("desktop/") == ("-desktop-" in name)
                    files.add(member)
                z.extractall(root)
        assert {"hc.py", "desktop/board.py", "desktop/workbench.py", "desktop/ui4/view.py",
                "workbench/center.py", "workbench/app_icons.py", "LICENSE", "desktop/LICENSE"} <= files
        assert not any(f.startswith(("desktop/", "workbench/")) and f.lower().endswith((".png", ".ico"))
                       for f in files), "Do not ship local application icons"

        def cli(*args, data=None):
            p = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", *args],
                               cwd=root, env=env, check=True, timeout=35, capture_output=True,
                               input=json.dumps(data) if data else "", encoding="utf8")
            return p.stdout

        if os.name == "nt":
            # Exercise the README entry point against the actual zip without touching the user profile.
            profile = root / "isolated profile"
            setup_env = dict(env, CODEX_HOME=str(profile))
            def install_ps(*args):
                subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                                str(root / "Setup.ps1"), *args], cwd=root, env=setup_env,
                               check=True, capture_output=True, timeout=50)
            install_ps("-Standalone")
            assert not (profile / "config.toml").exists()
            install_ps("-Endpoint", "hermes")
            core = next(row.split("  ")[1] for row in rows if "-core-" in row)
            expected = core.removeprefix("harness-connector-core-").removesuffix(".zip")
            initial = check_entry(root, profile, setup_env, expected)
            install_ps()
            assert check_entry(root, profile, setup_env, expected) == initial
            print("Windows PowerShell setup, registered MCP and reinstall verified")

        entry = json.loads(cli("tools/install.py", "--client", "hermes"))["mcpServers"]["harness_workbench"]
        assert entry["args"][-3:] == ["--client", "hermes", "serve"]
        assert '0 calls' in cli('examples/continuity_demo.py')
        assert "Unique = 5" in cli("examples/peer_demo.py")
        rows = json.loads(cli("workbench/center.py", "--client", "dsh", "task_list", "-", data={"state":"done"}))
        assert rows["total"] == 1 and rows["tasks"][0]["sender"] == "hermes"
        print("Standalone MCP configuration, manual peer handoff and offline example verified")
        if os.name == "nt" and importlib.util.find_spec("PyQt5"):
            cli("-c", """
import os, sys
from pathlib import Path
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path('desktop').resolve()))
import workbench, view, panels, app_icons
from PyQt5.QtCore import Qt
app = view.QApplication([])
view.setup(app)
board = view.Board()
board.setAttribute(Qt.WA_DontShowOnScreen)
board.show()
dialog = panels.Dispatch(board)
dialog.setAttribute(Qt.WA_DontShowOnScreen)
dialog.open()
app.processEvents()
assert board.cur['task']['state'] == 'done'
assert not board.grab().isNull()
assert all(not b.icon().isNull() for b in dialog.agentButtons)
for key in app_icons.DESKTOP_NAMES:
    assert 'data:image/png;base64,' in view.logo_html(key)
dialog.accept()
board.close()
app.processEvents()
""")
            print("Extracted workbench, peer buttons and inline icons verified")

        for endpoint in ("dsh", "hermes", "local", "auto"):
            cli("tools/install.py", "--codex-home", str(root / "profile"), "--endpoint", endpoint)
            status = json.loads(cli("hc.py", "connector_status"))
            assert status["endpoint"] == endpoint
            for end, found in status["installed"].items():
                if endpoint not in (end, "auto"):
                    assert not found and end not in status["routes"].values()
        task = json.loads(cli("hc.py", "dispatch", "-", data={
            "kind": "demo", "title": "example", "request_id": "bundle-1"}))
        res = json.loads(cli("hc.py", "task_wait", "-", data={"id": task["id"]}))
        assert res["state"] == "returned" and res["receipt"]["evidence"]["sum"] == 5
        done = json.loads(cli("hc.py", "review", "-", data={
            "id": task["id"], "decision": "approve", "note": "verified example"}))
        assert done["state"] == "approved"
        for _ in range(20):
            if not json.loads(cli("hc.py", "connector_status"))["worker"]:
                break
        else:
            raise AssertionError("worker did not release the queue")
        print("Extracted core and desktop sources, install, dispatch, result and review verified")


if __name__ == "__main__":
    check()
