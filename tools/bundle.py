"""Build reproducible source archives from staged blobs, never from the installed directory."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from connector import VERSION

def build():
    subprocess.run([sys.executable, "-B", str(ROOT / "tools/audit.py")], check=True)
    out = ROOT / "dist"
    out.mkdir(exist_ok=True)
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT).decode().rstrip("\0").split("\0")
    checks = []
    for name in ("core", "desktop"):
        dest = out / f"harness-connector-{name}-{VERSION}.zip"
        with zipfile.ZipFile(dest, "w") as z:
            for f in sorted(files):
                if name == "desktop" and not f.startswith("desktop/"):
                    continue
                if name == "core" and (f.startswith(("desktop/", ".github/")) or f == "tests/test_desktop.py"):
                    continue
                raw = subprocess.check_output(["git", "show", ":" + f], cwd=ROOT)
                z.writestr(zipfile.ZipInfo(f), raw, compress_type=zipfile.ZIP_DEFLATED)
        checks.append(hashlib.sha256(dest.read_bytes()).hexdigest() + "  " + dest.name)
    (out / "SHA256SUMS").write_text("\n".join(checks) + "\n", "ascii", newline="\n")
    print("\n".join(checks))


if __name__ == "__main__":
    build()
