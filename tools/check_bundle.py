"""Exercise an extracted build without the checkout, credentials or an installed profile."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import zipfile

out = Path(__file__).resolve().parents[1] / "dist"


def check():
    with tempfile.TemporaryDirectory(prefix="connector clean ") as stage:
        root = Path(stage)
        env = {**os.environ, "HC_HOME": str(root / "state")}
        env.pop("OPENCODE_GO_API_KEY", None)
        files = set()
        rows = (out / "SHA256SUMS").read_text("ascii").splitlines()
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
        assert {"hc.py", "desktop/board.py", "LICENSE", "desktop/LICENSE"} <= files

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
            install_ps("-Endpoint", "hermes")
            config = profile / "config.toml"
            initial = config.read_bytes()
            entry = tomllib.loads(initial.decode("utf8"))["mcp_servers"]["harness_connector"]
            assert str(root / "hc.py") in entry["args"] and entry["args"][-1] == "serve"
            assert json.loads(cli("hc.py", "connector_status"))["endpoint"] == "hermes"
            install_ps()
            assert config.read_bytes() == initial
            assert json.loads(cli("hc.py", "connector_status"))["endpoint"] == "hermes"
            print("Windows PowerShell auto-discovery, extracted setup and reinstall verified")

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
