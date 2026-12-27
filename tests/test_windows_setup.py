"""Windows installers must work without a registered py launcher or a desktop."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

from connector.shared import ROOT


@unittest.skipUnless(os.name == "nt", "Windows PowerShell setup")
class WindowsSetup(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="setup test 试用 ")
        self.addCleanup(tmp.cleanup)
        self.stage = Path(tmp.name)
        self.home = self.stage / "codex profile"
        self.cfg = self.home / "config.toml"
        self.env = dict(os.environ, CODEX_HOME=str(self.home), HC_HOME=str(self.stage / "state"))
        self.env.pop("OPENCODE_GO_API_KEY", None)

    def setup_ps(self, *args, ok=True):
        proc = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                               str(ROOT / "Setup.ps1"), *args], cwd=self.stage, env=self.env,
                              capture_output=True, timeout=30)
        self.assertEqual(proc.returncode == 0, ok, "unexpected PowerShell setup result")

    def test_failed_launcher_continues_to_interpreter(self):
        # A real venv executable called py.exe rejects launcher options on stderr.
        # Windows PowerShell 5.1 must keep searching after that native error.
        folder = self.stage / "probe"
        subprocess.run([sys.executable, "-I", "-B", "-m", "venv", "--without-pip", str(folder)],
                       capture_output=True, timeout=30, check=True)
        scripts = folder / "Scripts"
        exe = scripts / "python.exe"
        shutil.copyfile(exe, scripts / "py.exe")
        self.env["PATH"] = str(scripts) + os.pathsep + self.env["PATH"]
        probe = subprocess.run([str(scripts / "py.exe"), "-3.12", "-I", "-c", "pass"],
                               capture_output=True, timeout=10, env=self.env)
        self.assertNotEqual(probe.returncode, 0)
        self.assertTrue(probe.stderr)
        self.setup_ps("-Endpoint", "local")
        entry = tomllib.loads(self.cfg.read_text("utf8"))["mcp_servers"]["harness_connector"]
        self.assertEqual(Path(entry["command"]), exe.resolve())
        status = subprocess.run([entry["command"], *entry["args"][:-1], "connector_status"],
                                capture_output=True, env=self.env, check=True, timeout=15)
        self.assertEqual(json.loads(status.stdout)["endpoint"], "local")

    def test_explicit_interpreter_never_silently_changes(self):
        self.setup_ps("-Python", str(self.stage / "missing.exe"), ok=False)
        self.assertFalse(self.cfg.exists())
        self.setup_ps("-Python", sys.executable, "-CheckOnly")
        self.assertFalse(self.cfg.exists())
        self.assertFalse((self.stage / "state").exists())
