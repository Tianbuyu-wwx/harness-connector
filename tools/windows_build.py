# SPDX-License-Identifier: MIT
"""Build an offline x64 desktop installer from the two audited source archives."""
import argparse
import hashlib
from pathlib import Path
import os
import subprocess
import sys
import tempfile
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from connector import VERSION

DIST = ROOT / "dist"
EXE = DIST / f"Harness-Connector-{VERSION}-windows-x64.exe"
PYTHON = "https://www.python.org/ftp/python/3.13.17/python-3.13.17-embed-amd64.zip"
PY_SHA = "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38"
INNO = "https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe"
INNO_SHA = "a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def need(ok, why):
    if not ok:
        raise RuntimeError(why)


def fetch(cache, url, expected):
    local = cache / url.rsplit("/", 1)[-1]
    if not local.exists():
        with urlopen(url, timeout=90) as response:
            data = response.read()
        need(hashlib.sha256(data).hexdigest() == expected, "Unexpected upstream binary")
        local.write_bytes(data)
    need(digest(local) == expected, "Unexpected cache file " + local.name)
    return local


def extract(path, target):
    with zipfile.ZipFile(path) as archive:
        for info in archive.infolist():
            dest = (target / info.filename).resolve()
            need(dest.is_relative_to(target.resolve()), "Unexpected archive path")
            need(info.is_dir() or not dest.exists(), "Overlapping files " + info.filename)
            archive.extract(info, target)


def payload(stage, cache):
    sums = DIST / "SHA256SUMS"
    rows = [s for s in sums.read_text("ascii").splitlines() if s.endswith(".zip")]
    need(len(rows) == 2, "Build and verify the source archives first")
    for name in ("core", "desktop"):
        path = DIST / f"harness-connector-{name}-{VERSION}.zip"
        need(digest(path) + "  " + path.name in rows, "Wrong source bundle")
        extract(path, stage)
    py = stage / "python"
    extract(fetch(cache, PYTHON, PY_SHA), py)
    lock = stage / "installer/windows.lock"
    wheels = cache / "wheels"
    wheels.mkdir(exist_ok=True)
    expected = {line.split("--hash=sha256:")[1] for line in lock.read_text("ascii").splitlines()}
    files = {digest(p): p for p in wheels.glob("*.whl")}
    if not expected.issubset(files):
        subprocess.run([sys.executable, "-I", "-B", "-m", "pip", "download", "--disable-pip-version-check",
                        "--only-binary=:all:", "--no-deps", "--require-hashes", "--python-version", "3.13",
                        "--platform", "win_amd64", "--dest", str(wheels), "-r", str(lock)], check=True)
        files = {digest(p): p for p in wheels.glob("*.whl")}
    for sha in sorted(expected):
        extract(files[sha], py / "Lib/site-packages")
    (py / "python313._pth").write_text("python313.zip\n.\nLib/site-packages\nimport site\n", "ascii")
    probe = ("import sys,win32job,pythoncom,psutil,yaml,sqlite3,win32gui;"
             "from PyQt5.QtWidgets import QApplication; import qfluentwidgets;"
             "sys.path[:0]=['workbench','desktop/ui4']; import desk_ui; app=QApplication([]);"
             "assert sys.flags.isolated and sys.version_info[:2]==(3,13)")
    subprocess.run([py / "python.exe", "-I", "-B", "-c", probe], cwd=stage, check=True,
                   env=dict(os.environ, QT_QPA_PLATFORM="offscreen", PATH=os.environ["SystemRoot"] + r"\System32"))
    return rows


def build(cache):
    need(sys.platform == "win32", "Use a Windows x64 build host")
    cache.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(prefix="hc-build-") as tmp:
        root = Path(tmp)
        stage = root / "files"
        rows = payload(stage, cache)
        compiler = root / "compiler"
        subprocess.run([fetch(cache, INNO, INNO_SHA), "/PORTABLE=1", "/CURRENTUSER", "/VERYSILENT",
                        "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/DIR=" + str(compiler)], check=True)
        subprocess.run([compiler / "ISCC.exe", "/Qp", "/DVersion=" + VERSION, "/DPayload=" + str(stage),
                        "/DDest=" + str(DIST), stage / "installer/setup.iss"], check=True)
    rows.append(digest(EXE) + "  " + EXE.name)
    (DIST / "SHA256SUMS").write_text("\n".join(rows) + "\n", "ascii", newline="\n")
    print(rows[-1], EXE.stat().st_size, "bytes")


if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--cache", type=Path, default=DIST / "cache")
    build(cli.parse_args().cache.resolve())
