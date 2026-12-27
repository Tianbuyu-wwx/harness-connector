# SPDX-License-Identifier: GPL-3.0-only
"""Optional current-window hints. Call live() from the lookup/comparison job only.

No polling, history, disk access, process arguments or document inspection.
A match means a window is open, not that this is the authoritative copy.
No match can also mean a hidden path, unsupported window, or timed-out shell.
"""
import ntpath
import os
import re
import sys
import threading
import time
from urllib.parse import unquote

_LIMIT = 0.45
_busy = threading.Lock()
_EXPLORER = {'CabinetWClass', 'ExploreWClass'}
_EDITOR_CLASSES = ('Chrome_WidgetWin_', 'SunAwtFrame', 'Notepad', 'PX_WINDOW_CLASS',
                   'HwndWrapper[', 'wndclass_desked_gsk')
_EDITORS = frozenset({
    'code.exe', 'code - insiders.exe', 'vscodium.exe', 'cursor.exe', 'windsurf.exe',
    'notepad++.exe', 'notepad.exe', 'sublime_text.exe', 'devenv.exe', 'idea64.exe',
    'pycharm64.exe', 'webstorm64.exe', 'clion64.exe', 'rider64.exe', 'goland64.exe',
})
_SUFFIX = re.compile(
    r' [-–—•] (?:Visual Studio Code(?: - Insiders)?|VSCodium|Cursor|Windsurf|'
    r'Notepad\+\+|Notepad|记事本|Sublime Text|Microsoft Visual Studio|'
    r'IntelliJ IDEA|PyCharm|WebStorm|CLion|Rider|GoLand)$', re.I)


def _key(s):
    """Lexical comparisons only. The caller validates the candidate roots."""
    if not re.match(r'^[A-Za-z]:[\\/]', s) or len(s) > 4096:
        return ''
    s = s.replace('/', '\\').rstrip('\\')
    if re.search(r'[\x00-\x1f:<>*?"|…]|\.\.\.', s[2:]):
        return ''
    if any(not p or p[-1] in ' .' for p in s[3:].split('\\')):
        return ''
    return ntpath.normcase(s)


def _caption(title):
    # Accept one complete absolute path, never infer one from a project name.
    if len(re.findall(r'[A-Za-z]:[\\/]', title)) != 1 or '…' in title:
        return ''
    title = _SUFFIX.sub('', title)
    quoted = re.search(r'(\[|\(|")([A-Za-z]:[\\/].+)(\]|\)|")$', title)
    if quoted and {'[': ']', '(': ')', '"': '"'}[quoted[1]] == quoted[3]:
        return _key(quoted[2])
    m = re.search(r'(?:^| [-–—•] )[●* ]*([A-Za-z]:[\\/].+)$', title)
    return _key(m[1]) if m else ''


def _folder(url):
    if not isinstance(url, str) or not re.match('^file:///[a-z]:/', url, re.I):
        return ''
    if re.search(r'[?#]|%(?:2f|5c|00)', url, re.I):
        return ''
    try:
        return _key(unquote(url[8:], errors='strict'))
    except UnicodeError:
        return ''


def _explorer_paths(handles, deadline):
    """Address a running Explorer only. Never read its page or document."""
    import pythoncom as com

    def prop(obj, name, *args):
        return obj.Invoke(obj.GetIDsOfNames(name), 0,
                          com.DISPATCH_METHOD | com.DISPATCH_PROPERTYGET, True, *args)

    def enumerate_folders():
        # In-process automation object only. Never launch a shell or navigate.
        shell = com.CoCreateInstance(com.MakeIID('{13709620-C279-11CE-A49E-444553540000}'),
                                     None, com.CLSCTX_INPROC_SERVER, com.IID_IDispatch)
        windows = prop(shell, 'Windows')
        found = []
        for i in range(min(64, int(prop(windows, 'Count')))):
            if time.monotonic() >= deadline:
                break
            try:
                window = prop(windows, 'Item', i)
                if int(prop(window, 'HWND')) in handles:
                    folder = _folder(prop(window, 'LocationURL'))
                    if folder:
                        found.append(folder)
            except (com.com_error, TypeError, ValueError, AttributeError):
                continue  # The window may have closed since enumeration.
        return found

    com.CoInitializeEx(com.COINIT_APARTMENTTHREADED)
    try:
        return enumerate_folders()
    finally:
        com.CoUninitialize()


def _windows(deadline):
    import ctypes
    from ctypes import wintypes as wt
    import win32gui as gui
    import win32process

    kernel = ctypes.WinDLL('kernel32')
    kernel.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel.OpenProcess.restype = wt.HANDLE
    kernel.CloseHandle.argtypes = [wt.HANDLE]
    query = kernel.QueryFullProcessImageNameW
    query.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
    title = ctypes.WinDLL('user32').GetWindowTextW
    title.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]

    def image(pid):
        handle = kernel.OpenProcess(0x1000, False, pid)  # query limited information
        if not handle:
            return ''
        try:
            buf = ctypes.create_unicode_buffer(2048)
            size = wt.DWORD(len(buf))
            if query(handle, 0, buf, ctypes.byref(size)):
                return ntpath.basename(buf.value).lower()
            return ''
        finally:
            kernel.CloseHandle(handle)

    programs = {}
    explorer = set()
    editors = []

    def visit(hwnd, unused):
        try:
            if time.monotonic() >= deadline or not gui.IsWindowVisible(hwnd):
                return True
            cls = gui.GetClassName(hwnd)
            if cls not in _EXPLORER and not cls.startswith(_EDITOR_CLASSES):
                return True
            pid = win32process.GetWindowThreadProcessId(hwnd)[1]
            if not pid or pid == os.getpid():
                return True
            if pid not in programs:
                programs[pid] = image(pid)
            app = programs[pid]
            if cls in _EXPLORER and app == 'explorer.exe':
                explorer.add(hwnd)
            elif app in _EDITORS:
                buf = ctypes.create_unicode_buffer(2048)
                if 0 < title(hwnd, buf, len(buf)) < len(buf) - 1:
                    path = _caption(buf.value)
                    if path:
                        editors.append(path)
        except (OSError, gui.error, ValueError):
            pass
        return True

    gui.EnumWindows(visit, None)
    folders = _explorer_paths(explorer, deadline) if explorer and time.monotonic() < deadline else []
    return editors, folders


def _matches(roots, editors, folders):
    # For nested candidates, only the nearest containing candidate gets a hint.
    ranked = sorted(roots, key=len, reverse=True)
    out = {}
    for source, paths in (('编辑器', editors), ('资源管理器', folders)):
        for path in paths:
            root = next((r for r in ranked if path == r or path.startswith(r + '\\')), None)
            if root is None:
                continue
            hint = ('编辑器已打开项目路径' if source == '编辑器' else
                    '资源管理器已打开此目录' if path == root else '资源管理器已打开子目录')
            for raw in roots[root]:
                if raw not in out or (source == '资源管理器' and path == root and
                                      out[raw] == '资源管理器已打开子目录'):
                    out[raw] = hint
    return out


def live(roots):
    """Return approved input spellings mapped to coarse, transient path hints."""
    if os.name != 'nt':
        return {}
    qt = sys.modules.get('PyQt5.QtWidgets')
    if qt and threading.current_thread() is threading.main_thread() and qt.QApplication.instance():
        return {}  # GUI callers must use the existing background job.
    allowed = {}
    for root in roots:
        raw = str(root)
        key = _key(raw)
        if key:
            allowed.setdefault(key, []).append(raw)
    if not allowed or not _busy.acquire(blocking=False):
        return {}
    result = []
    deadline = time.monotonic() + _LIMIT

    def collect():
        try:
            editors, folders = _windows(deadline)
            if time.monotonic() < deadline:
                result.append(_matches(allowed, editors, folders))
        except Exception:
            pass  # Optional signal. Never report other window data or COM errors.
        finally:
            _busy.release()

    worker = threading.Thread(target=collect, name='ProjectWindowHint', daemon=True)
    try:
        worker.start()
    except RuntimeError:
        _busy.release()
        return {}
    worker.join(max(0, deadline - time.monotonic()))
    return result[0] if result else {}
