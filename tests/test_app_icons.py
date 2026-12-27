"""Local resource lookup, invalid input and native handle ownership."""
import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "workbench"))
import app_icons as icons


def archive(path, *, name="codex-app-ga-logo.123abc.png", offset="4", unpacked=False, width=96):
    # Synthetic metadata and header only. No third-party artwork in fixtures.
    header = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + struct.pack(">II", width, 96) + bytes(12)
    index = json.dumps({name: dict(size=len(header), offset=offset, unpacked=unpacked)}).encode()
    padded = index + bytes(-len(index) % 4)
    path.write_bytes(struct.pack("<4I", 4, len(padded)+8, len(padded)+4, len(index)) + padded + b"skip" + header)
    return header


class AppIconTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.clear()
        self.addCleanup(self.clear)

    def clear(self):
        icons.desktop_exe.cache_clear()
        icons.codex_logo.cache_clear()
        icons._registered.cache_clear()

    def test_store_update_uses_registered_package(self):
        exe = self.home / "app" / "Codex.exe"
        exe.parent.mkdir()
        exe.touch()
        with patch.object(icons, "sys", SimpleNamespace(platform="win32")), \
                patch.object(icons, "_store_roots", return_value=[self.home]) as packages, \
                patch.object(icons, "_local_file", side_effect=lambda path: path.is_file()), \
                patch.object(icons, "_registered", side_effect=AssertionError("unnecessary registry scan")):
            for _ in range(3):
                self.assertEqual(icons.desktop_exe("codex"), exe)
            packages.assert_called_once_with()

    def test_wrong_executable_and_unknown_mailbox(self):
        with patch.object(icons, "sys", SimpleNamespace(platform="win32")), \
                patch.object(icons, "_candidates", return_value=[self.home/"wscript.exe", self.home/"uninstall.exe"]) as paths, \
                patch.object(icons, "_local_file", side_effect=AssertionError("unexpected path")):
            self.assertIsNone(icons.desktop_exe("dsh"))
            self.assertIsNone(icons.desktop_exe("editor"))
            paths.assert_called_once_with("dsh")

    def test_bounded_package_reader(self):
        file = self.home / "webview.asar"
        expected = archive(file)
        with file.open("rb") as stream:
            self.assertEqual(icons._logo_bytes(stream), expected)
        for args in (dict(name="some-other-app.png"), dict(width=65535), dict(unpacked=True),
                     dict(offset="-1"), dict(offset="9999999999")):
            archive(file, **args)
            with file.open("rb") as stream:
                self.assertIsNone(icons._logo_bytes(stream))
        file.write_bytes(struct.pack("<4I", 4, 20000008, 20000004, 20000000))
        with file.open("rb") as stream:
            self.assertIsNone(icons._logo_bytes(stream))

    def test_broken_archive_falls_back_to_executable_and_releases_handle(self):
        exe = self.home / "Codex.exe"
        (self.home/"resources").mkdir()
        (self.home/"resources/webview.asar").write_bytes(b"bad")
        with patch.object(icons, "desktop_exe", return_value=exe), \
                patch.object(icons, "_local_file", return_value=True), \
                patch.object(icons, "_extract", return_value=123) as extract, \
                patch.object(icons, "_destroy") as destroy:
            with self.assertRaisesRegex(RuntimeError, "paint"):
                with icons.native_icon("codex") as handle:
                    self.assertEqual(handle, 123)
                    raise RuntimeError("paint")
            extract.assert_called_once_with(exe, 128)
            destroy.assert_called_once_with(123)

    def test_resource_preference_and_missing_icon(self):
        exe = self.home / "Hermes.exe"
        with patch.object(icons, "desktop_exe", return_value=exe), \
                patch.object(icons, "_local_file", return_value=True), \
                patch.object(icons, "_extract", side_effect=[OSError(), None]) as extract, \
                patch.object(icons, "_destroy") as destroy:
            with icons.native_icon("hermes") as handle:
                self.assertIsNone(handle)
            self.assertEqual([e.args[0] for e in extract.call_args_list], [self.home/"resources/icon.ico", exe])
            destroy.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32" and importlib.util.find_spec("win32com"), "Windows desktop")
    def test_local_shortcut(self):
        import pythoncom
        from win32com.shell import shell
        target = self.home / "custom/Hermes.exe"
        target.parent.mkdir()
        target.touch()
        programs = self.home / "Microsoft/Windows/Start Menu/Programs"
        programs.mkdir(parents=True)
        link = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                          shell.IID_IShellLink)
        link.SetPath(str(target))
        link.QueryInterface(pythoncom.IID_IPersistFile).Save(str(programs/"Hermes.lnk"), 1)
        del link
        with patch.dict(icons.os.environ, APPDATA=str(self.home)), \
                patch.object(icons, "_standard_paths", return_value=[]), \
                patch.object(icons, "_registered", return_value={"hermes": []}):
            self.assertEqual(icons.desktop_exe("hermes"), target)
