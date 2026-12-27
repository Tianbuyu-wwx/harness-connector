# SPDX-License-Identifier: MIT
"""Read local Windows desktop icons without launching clients or keeping files."""
from contextlib import contextmanager
import ctypes as ct
from ctypes import wintypes as wt
from functools import lru_cache
import json
import mmap
import os
import struct
from pathlib import Path
import re
import sys

# The registered package family is stable across Store updates and architectures.
CODEX_FAMILY = "OpenAI.Codex_2p2nqsd0c76g0"
DESKTOP_NAMES = {
    "codex": ("Codex", "OpenAI Codex"),
    "hermes": ("Hermes", "Hermes Desktop"),
    "dsh": ("DeepSeek Harness",),
}


def _store_roots():
    """Query only the current user's Codex package, never enumerate WindowsApps."""
    kernel = ct.WinDLL("kernel32")
    packages = kernel.GetPackagesByPackageFamily
    size_ptr = ct.POINTER(wt.DWORD)
    packages.argtypes = [wt.LPCWSTR, size_ptr, ct.POINTER(wt.LPWSTR), size_ptr, wt.LPWSTR]
    location = kernel.GetPackagePathByFullName
    location.argtypes = [wt.LPCWSTR, size_ptr, wt.LPWSTR]
    count, chars = wt.DWORD(), wt.DWORD()
    if packages(CODEX_FAMILY, ct.byref(count), None, ct.byref(chars), None) != 122:
        return
    if not (0 < count.value <= 64 and 0 < chars.value <= 65536):
        return
    names = (wt.LPWSTR * count.value)()
    buffer = ct.create_unicode_buffer(chars.value)
    if packages(CODEX_FAMILY, ct.byref(count), names, ct.byref(chars), buffer):
        return
    for name in names[:count.value]:
        length = wt.DWORD()
        if location(name, ct.byref(length), None) == 122 and 0 < length.value <= 32768:
            path = ct.create_unicode_buffer(length.value)
            if not location(name, ct.byref(length), path):
                yield Path(path.value)


def _standard_paths(key):
    local = Path.home() / "AppData/Local"
    roots = [Path(os.environ.get("LOCALAPPDATA") or local), local]
    if key == "codex":
        try:
            for root in _store_roots():
                yield root / "app/Codex.exe"
        except (OSError, AttributeError):
            pass
    if key == "hermes":
        homes = [root / "hermes" for root in roots]
        if os.getenv("HERMES_HOME"):
            homes.insert(0, Path(os.environ["HERMES_HOME"]))
        for home in homes:
            yield home / "hermes-agent/apps/desktop/release/win-unpacked/Hermes.exe"
    dirs = [root / "Programs" for root in roots]
    dirs.extend(Path(os.environ[k]) for k in ("ProgramFiles", "ProgramFiles(x86)") if os.getenv(k))
    for folder in dirs:
        for name in DESKTOP_NAMES[key]:
            yield folder / name / (name + ".exe")


def _reg_value(handle, name):
    import winreg
    try:
        value, kind = winreg.QueryValueEx(handle, name)
        if kind in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
            return os.path.expandvars(value.strip())
    except OSError:
        pass
    return ""


@lru_cache(maxsize=1)
def _registered():
    """Lazy fallback for custom installs. Read only matching application paths."""
    import winreg
    base = r"Software\Microsoft\Windows\CurrentVersion"
    names = {name.casefold(): key for key, variants in DESKTOP_NAMES.items() for name in variants}
    found = {key: [] for key in DESKTOP_NAMES}
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            access = winreg.KEY_READ | view
            for name, key in names.items():
                try:
                    with winreg.OpenKey(hive, base + "\\App Paths\\" + name + ".exe", 0, access) as app:
                        found[key].append(Path(_reg_value(app, None).strip('"')))
                except OSError:
                    continue
            try:
                with winreg.OpenKey(hive, base + "\\Uninstall", 0, access) as group:
                    for i in range(winreg.QueryInfoKey(group)[0]):
                        try:
                            with winreg.OpenKey(group, winreg.EnumKey(group, i), 0, access) as app:
                                title = _reg_value(app, "DisplayName").casefold()
                                key = names.get(re.sub(r" v?\d+(?:\.\d+)*$", "", title))
                                if not key:
                                    continue
                                root = _reg_value(app, "InstallLocation").strip('"')
                                icon = _reg_value(app, "DisplayIcon")
                                if icon:
                                    found[key].append(Path(re.sub(r",\s*-?\d+$", "", icon).strip('"')))
                                if root:
                                    for variant in DESKTOP_NAMES[key]:
                                        found[key].append(Path(root) / (variant + ".exe"))
                        except OSError:
                            continue
            except OSError:
                continue
    return found


def _shortcut_paths(key):
    # Read existing shortcuts by exact name. Do not resolve, follow or launch them.
    folders = [Path(os.environ[k]) / "Microsoft/Windows/Start Menu/Programs"
               for k in ("APPDATA", "PROGRAMDATA") if os.getenv(k)]
    folders.append(Path.home() / "Desktop")
    for folder in folders:
        for name in DESKTOP_NAMES[key]:
            for link in (folder / (name + ".lnk"), folder / name / (name + ".lnk")):
                try:
                    if not _local_file(link):
                        continue
                    import pythoncom
                    from win32com.shell import shell
                    try:
                        pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
                        initialized = True
                    except pythoncom.com_error as error:
                        if error.hresult != -2147417850:  # RPC_E_CHANGED_MODE
                            continue
                        initialized = False
                    try:
                        shortcut = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None,
                                                             pythoncom.CLSCTX_INPROC_SERVER, shell.IID_IShellLink)
                        try:
                            shortcut.QueryInterface(pythoncom.IID_IPersistFile).Load(str(link), 0)
                            target, _ = shortcut.GetPath(shell.SLGP_RAWPATH)
                        finally:
                            del shortcut
                    finally:
                        if initialized:
                            pythoncom.CoUninitialize()
                    if target:
                        yield Path(os.path.expandvars(target))
                except Exception:
                    # A broken link or missing optional COM bindings affects only this candidate.
                    continue


def _candidates(key):
    yield from _standard_paths(key)
    yield from _registered()[key]
    yield from _shortcut_paths(key)


def _local_file(path):
    # Never ask the shell for a network path or follow a link to a remote share.
    if not path.is_absolute() or len(path.drive) != 2 or ".." in path.parts:
        return False
    if ct.windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3):
        return False
    return path.is_file() and path.resolve(strict=True) == path


@lru_cache(maxsize=3)
def desktop_exe(key):
    if key not in DESKTOP_NAMES or sys.platform != "win32":
        return None
    names = {x.casefold() + ".exe" for x in DESKTOP_NAMES[key]}
    seen = set()
    try:
        for path in _candidates(key):
            if path in seen or path.name.casefold() not in names:
                continue
            seen.add(path)
            try:
                if _local_file(path):
                    return path
            except (OSError, ValueError, RuntimeError):
                continue
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _resources(key, exe):
    if key == "hermes":
        resource = exe.parent / "resources/icon.ico"
        try:
            if _local_file(resource):
                yield resource
        except (OSError, ValueError, RuntimeError):
            pass
    yield exe


def _logo_bytes(file):
    """Read one packed image from Electron's ASAR. Map only the bounded index."""
    magic, header, payload, length = struct.unpack("<4I", file.read(16))
    if (magic != 4 or header != payload + 4 or not 8 <= header - length <= 11
            or not 0 < length <= 16 * 1024 * 1024
            or 8 + header > os.fstat(file.fileno()).st_size):
        return None
    with mmap.mmap(file.fileno(), 16 + length, access=mmap.ACCESS_READ) as index:
        # The content hash and the directory offset both change on upgrade.
        pos = index.find(b'"codex-app-ga-logo.')
        if pos < 0:
            return None
        entry = index[pos:pos+4096]
        key = re.match(rb'"codex-app-ga-logo\.[a-zA-Z0-9_-]{1,80}\.png"\s*:\s*', entry)
        if not key:
            return None
        meta, _ = json.JSONDecoder().raw_decode(entry[key.end():].decode("utf8", "replace"))
    if not isinstance(meta, dict) or meta.get("unpacked"):
        return None
    size, offset = meta.get("size"), meta.get("offset")
    if not (type(size) is int and 33 <= size <= 512 * 1024 and isinstance(offset, str)
            and re.fullmatch("[0-9]{1,12}", offset)):
        return None
    start = 8 + header + int(offset)
    if start + size > os.fstat(file.fileno()).st_size:
        return None
    file.seek(start)
    data = file.read(size)
    if (len(data) == size and data.startswith(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
            and all(1 <= n <= 1024 for n in struct.unpack(">II", data[16:24]))):
        return data
    return None


@lru_cache(maxsize=1)
def codex_logo():
    # Some Store releases ship a launcher without its own icon. Their shell
    # icon belongs to a different product, so use the bundled Codex artwork.
    exe = desktop_exe("codex")
    if exe:
        archive = exe.parent / "resources/webview.asar"
        try:
            if _local_file(archive):
                with archive.open("rb") as file:
                    return _logo_bytes(file)
        except (OSError, ValueError, RuntimeError, struct.error, OverflowError):
            pass
    return None


def _from_png(data, size):
    create = ct.WinDLL("user32").CreateIconFromResourceEx
    create.argtypes = [ct.c_char_p, wt.DWORD, wt.BOOL, wt.DWORD, ct.c_int, ct.c_int, wt.UINT]
    create.restype = wt.HICON
    return create(data, len(data), True, 0x30000, size, size, 0)


def _extract(path, size):
    extract = ct.WinDLL("shell32").SHDefExtractIconW
    extract.argtypes = [wt.LPCWSTR, ct.c_int, wt.UINT, ct.POINTER(wt.HICON), ct.POINTER(wt.HICON), wt.UINT]
    extract.restype = ct.c_long
    handle = wt.HICON()
    status = extract(str(path), 0, 0, ct.byref(handle), None, size)
    if status == 0:
        return handle.value
    if handle.value:
        _destroy(handle.value)
    return None


def _destroy(handle):
    destroy = ct.WinDLL("user32").DestroyIcon
    destroy.argtypes = [wt.HICON]
    destroy(handle)


@contextmanager
def native_icon(key, size=128):
    """Borrow an HICON until the caller has finished drawing or copying it."""
    handle = None
    exe = desktop_exe(key)
    if exe and key == "codex":
        data = codex_logo()
        if data:
            try:
                handle = _from_png(data, size)
            except (OSError, AttributeError, ValueError):
                pass
    if exe and not handle:
        for path in _resources(key, exe):
            try:
                handle = _extract(path, size)
            except (AttributeError, OSError, ValueError):
                continue
            if handle:
                break
    try:
        yield handle
    finally:
        if handle:
            _destroy(handle)
