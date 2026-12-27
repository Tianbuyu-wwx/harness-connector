import json
import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from connector import VERSION
from connector.core import Center
from connector.shared import ROOT
from tools.check_bundle import check_entry
from tools.install import register


class InstallTest(unittest.TestCase):
    def test_safe_reinstall(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HC_HOME": d}):
            f = Path(d) / "config.toml"
            f.write_text('[mcp_servers.example]\ncommand="example"\n', "utf8")
            register(d)
            self.assertEqual(register(d), "already registered")
            table = tomllib.loads(f.read_text("utf8"))["mcp_servers"]
            self.assertEqual(set(table), {"example", "harness_connector", "harness_workbench"})
            self.assertEqual(table["example"]["command"], "example")
            self.assertTrue(next(Path(d).glob("backups/*/config.toml")).is_file())

    def test_registration_identity_and_startup(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HC_HOME": d}):
            base = Path(d)
            Center(base).select_endpoint("hermes")
            register(base)
            config = base / "config.toml"
            original = config.read_text("utf8")
            def substitute(other):
                updated = original.replace(json.dumps(str(ROOT / "hc.py"), ensure_ascii=False),
                                           json.dumps(str(other), ensure_ascii=False))
                self.assertNotEqual(updated, original)
                config.write_text(updated, "utf8")
            substitute(ROOT / "tools" / ".." / "hc.py")
            self.assertEqual(check_entry(ROOT, base, os.environ, VERSION), config.read_bytes())
            wrong = base / "hc.py"
            wrong.write_bytes((ROOT / "hc.py").read_bytes())
            substitute(wrong)
            with self.assertRaisesRegex(AssertionError, "registered core differs"):
                check_entry(ROOT, base, os.environ, VERSION)

    def test_collision(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HC_HOME": d}):
            f = Path(d) / "config.toml"
            value = '[mcp_servers.harness_connector]\ncommand="other"\n'
            f.write_text(value, "utf8")
            with self.assertRaises(RuntimeError):
                register(d)
            self.assertEqual(f.read_text("utf8"), value)
