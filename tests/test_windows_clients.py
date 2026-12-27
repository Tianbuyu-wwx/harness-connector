"""Config fixture tests. Do not inspect or register the developer's actual clients."""
from importlib.util import find_spec
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import windows_clients as clients


class Profiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="hc profiles ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.state = self.root / "state"
        self.path = self.root / "profile"

    def roundtrip(self, key, text):
        data = text.encode("utf8")
        self.path.write_bytes(data)
        self.assertEqual(clients.configure(key, self.path, self.state), "ready")
        updated = self.path.read_bytes()
        parsed = clients.parse(key, updated.decode("utf-8-sig"))
        if key in ("codex", "hermes"):
            self.assertEqual(parsed["mcp_servers"][clients.SERVER], clients.entry(key)[clients.SERVER])
        else:
            self.assertIn(clients.entry(key), parsed)
        self.assertEqual(clients.configure(key, self.path, self.state), "ready")
        self.assertEqual(self.path.read_bytes(), updated)
        self.assertEqual(clients.configure(key, self.path, self.state, True), "removed")
        self.assertEqual(self.path.read_bytes(), data)

    def test_toml_and_backup(self):
        self.roundtrip("codex", '\ufeff# user\r\n[mcp_servers.example]\r\ncommand="example"')
        self.assertEqual(len(list((self.state / "backups").glob("*.bak"))), 2)

    def test_manual_edit_is_retained(self):
        clients.configure("codex", self.path, self.state)
        with self.path.open("ab") as f:
            f.write(b'[project]\nname="a"\n')
        clients.configure("codex", self.path, self.state, True)
        self.assertEqual(self.path.read_bytes(), b'[project]\nname="a"\n')

    def test_unmanaged_or_modified_is_untouched(self):
        self.path.write_bytes(b'[mcp_servers.harness_workbench]\ncommand="manual"')
        with self.assertRaises(clients.Conflict):
            clients.configure("codex", self.path, self.state)
        self.path.unlink()
        clients.configure("codex", self.path, self.state)
        modified = self.path.read_bytes().replace(b"sec = 15", b"sec = 30")
        self.path.write_bytes(modified)
        for remove in (False, True):
            with self.assertRaises(clients.Conflict):
                clients.configure("codex", self.path, self.state, remove)
            self.assertEqual(self.path.read_bytes(), modified)

    @unittest.skipUnless(os.name == "nt", "Windows executable names")
    def test_legacy_marked_codex_can_be_reverted(self):
        text = clients.insert("codex", "")[2].replace("Harness Connector Windows", "managed harness_connector")
        self.roundtrip("codex", text)

    def test_reject_hardlink_and_concurrent_edit(self):
        self.path.write_bytes(b"# test")
        other = self.root / "second"
        os.link(self.path, other)
        with self.assertRaises(clients.Conflict):
            clients.configure("codex", self.path, self.state)
        other.unlink()
        real = clients.replace
        def race(path, data):
            real(path, data)
            if path.suffix == ".json":
                self.path.write_bytes(b"# newer")
        with patch.object(clients, "replace", race), self.assertRaises(clients.Conflict):
            clients.configure("codex", self.path, self.state)
        self.assertEqual(self.path.read_bytes(), b"# newer")
        self.assertFalse((self.state / "codex.json").exists())

    def test_empty_machine_then_cli_or_profile(self):
        paths = {k: self.root / k / "cfg" for k in clients.PROFILES}
        with patch.object(clients, "profiles", return_value=paths), patch.object(clients, "HOME", self.root), \
             patch.object(clients, "desktop_exe", return_value=None), patch.object(clients.shutil, "which") as cli:
            cli.return_value = None
            self.assertEqual(set(clients.sync().values()), {"absent"})
            self.assertFalse(any(p.exists() for p in paths.values()))
            cli.side_effect = lambda name: name == "codex"
            self.assertEqual(clients.sync()["codex"], "ready")
            cli.return_value = None
            cli.side_effect = None
            self.assertEqual(clients.detect(paths), {"codex"})
            self.assertEqual(clients.sync(True)["codex"], "removed")
            self.assertFalse(paths["codex"].exists())

    @unittest.skipUnless(find_spec("yaml"), "installer YAML dependency")
    def test_yaml_block_flow_comments_and_boundaries(self):
        for key, texts in {
            "hermes": ["", "{}", "# comment", "model: demo", "mcp_servers:\nnext: true\n",
                       "mcp_servers: {} # keep", "mcp_servers: null", "{other: value}",
                       "mcp_servers: {other: {},}", "# first\r\nmcp_servers:\r\n  other: {}\r\nend: ok\r\n",
                       "---\nmcp_servers:\n  other: {}\n...\n"],
            "desktop": ["", "[]", "- insert: []", "[{insert: []}]", "[] # note\n"],
            "acp": ["# begin\n- insert:\n  - id: other\n# more\n"]
        }.items():
            for text in texts:
                with self.subTest(key=key, text=text):
                    self.roundtrip(key, text)

    @unittest.skipUnless(find_spec("yaml"), "installer YAML dependency")
    def test_bad_yaml_does_not_block_another_peer(self):
        paths = {k: self.root / k for k in clients.PROFILES}
        for k, text in (("hermes", "mcp_servers: {bad"), ("desktop", "- insert: [{id: mcp-harness-workbench}]"),
                        ("acp", "[]")):
            paths[k].write_text(text, "utf8")
        with patch.object(clients, "profiles", return_value=paths), patch.object(clients, "HOME", self.root), \
             patch.object(clients, "desktop_exe", return_value=None), patch.object(clients.shutil, "which", return_value=None):
            result = clients.sync()
            self.assertEqual(result, dict(codex="absent", hermes="invalid", desktop="conflict", acp="ready"))
            self.assertEqual(paths["hermes"].read_text("utf8"), "mcp_servers: {bad")
            self.assertNotIn("mcp_servers", json.dumps(result))
            for text in ("mcp_servers: {}\nmcp_servers: {}\n", "mcp_servers: &a {}\nother: *a\n"):
                with self.assertRaises(clients.Conflict):
                    clients.insert("hermes", text)
