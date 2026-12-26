import os
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from tools.install import register


class InstallTest(unittest.TestCase):
    def test_safe_reinstall(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HC_HOME": d}):
            f = Path(d) / "config.toml"
            f.write_text('[mcp_servers.example]\ncommand="example"\n', "utf8")
            register(d)
            self.assertEqual(register(d), "already registered")
            table = tomllib.loads(f.read_text("utf8"))["mcp_servers"]
            self.assertEqual(set(table), {"example", "harness_connector"})
            self.assertEqual(table["example"]["command"], "example")
            self.assertTrue(next(Path(d).glob("backups/*/config.toml")).is_file())

    def test_collision(self):
        with tempfile.TemporaryDirectory() as d, patch.dict(os.environ, {"HC_HOME": d}):
            f = Path(d) / "config.toml"
            value = '[mcp_servers.harness_connector]\ncommand="other"\n'
            f.write_text(value, "utf8")
            with self.assertRaises(RuntimeError):
                register(d)
            self.assertEqual(f.read_text("utf8"), value)
