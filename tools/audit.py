"""Check the actual Git index. Do not print offending text in CI logs."""
import hashlib
import re
import subprocess
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from connector import VERSION, MODEL
from connector.shared import PRIVATE


def git(*args):
    return subprocess.check_output(["git", *args], cwd=root)


# Captured with a synthetic database. Re-review pixels and PNG chunks on change.
SCREENSHOTS = {
    "docs/images/workbench-v150.png": "1a29869c66925609afaabeb9526e1770f475ccb0a4ec3b1be1c6b43d4aa156c6",
    "docs/images/workbench-v100.png": "b6401cdacea28ff4b5f04620327a2a87f7cbce57e71a14c28854b76858711f57",
    "docs/images/workbench-v080.png": "1bfcbcb54de17725d778098010d3f2215b98f375e2cd400b2d298faf877a372e",
    "docs/images/dispatch-v050.png": "1e7008740999fb57f20cfb9ecce5fdcd66105fc5ad651433baf31fc4b43cb8f4",
    "docs/images/receipt-v050.png": "c17c1d5b693c9c81bcd53f5ad3a9b082196e8d9688cc18483de2e74a96678173",
    "docs/images/workbench-v050.png": "a78fd2e097654d8723eb38f78899d4c3b8f93a6394ddfcbabda53f00cfc13c3d",
}


def approved(path):
    if path in SCREENSHOTS:
        return True
    return re.fullmatch(
        r"(?:\.gitattributes|\.gitignore|README(?:\.en)?\.md|LICENSE|CHANGELOG\.md|SECURITY\.md|hc\.py|Setup\.ps1|AGENTS\.md|"
        r"installer/(?:setup\.iss|verify\.ps1|windows\.lock)|"
        r"connector/(?:[a-z_]+\.py|(?:model|restricted)\.yml)|tests/test_[a-z_]+\.py|"
        r"workbench/(?:[a-z0-9_]+\.py|(?:answer|edit)\.json|requirements\.txt)|examples/(?:check_batch|peer_demo|continuity_demo)\.py|"
        r"desktop/ui4/(?:[a-z0-9_]+\.py|mark\.svg|LUCIDE-LICENSE)|"
        r"desktop/(?:board\.py|workbench\.py|LICENSE|requirements\.txt)|tools/[a-z_]+\.py|docs/[a-z-]+\.md|skills/codex-harness-routing/SKILL\.md|"
        r"\.github/workflows/ci\.yml)", path)


def staged():
    rows = git("ls-files", "--stage", "-z").decode().rstrip("\0").split("\0")
    ids = {}
    for row in rows:
        info, path = row.split("\t", 1)
        mode, oid, stage = info.split()
        if stage != "0" or mode not in ("100644", "100755") or not approved(path):
            raise SystemExit("Unapproved file, stage or link")
        ids[path] = oid
    import io
    batch = subprocess.check_output(["git", "cat-file", "--batch"], cwd=root,
                                    input="".join(i+"\n" for i in ids.values()).encode())
    data = io.BytesIO(batch)
    for path, oid in ids.items():
        key, kind, size = data.readline().decode().split()
        if key != oid or kind != "blob":
            raise SystemExit("Invalid index entry")
        yield path, data.read(int(size))
        if data.read(1) != b"\n":
            raise SystemExit("Invalid batch")


def audit():
    paths = git("ls-files", "-z").decode().strip("\0").split("\0")
    problems = []
    workflow = git("show", ":.github/workflows/ci.yml").decode("utf8")
    try:
        import yaml
    except ImportError:
        if "--release" in sys.argv:
            raise SystemExit("Install PyYAML for the release check")
    else:
        jobs = yaml.safe_load(workflow)["jobs"]
        for job in ("verify", "desktop", "release-windows"):
            if not jobs[job]["steps"] or not all(isinstance(s.get("run", ""), str) for s in jobs[job]["steps"]):
                problems.append("workflow steps invalid")
    for p, data in staged():
        if p in SCREENSHOTS:
            if hashlib.sha256(data).hexdigest() != SCREENSHOTS[p]:
                problems.append("unreviewed screenshot " + p)
            continue
        if len(data) > 250000 or b"\0" in data:
            problems.append("unexpected size or binary")
            continue
        text = data.decode("utf-8")
        if p == "desktop/LICENSE" and text.startswith("                    GNU GENERAL PUBLIC LICENSE"):
            continue
        if PRIVATE.search(text) or re.search(r"(?i)\b[A-Z]:[\\/]|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|"
                                            r"\bHC-[0-9a-f]{12}\b|T-[0-9A-F]{10}\b", text):
            problems.append("possible private data in " + p)
    for p in ("README.md", "README.en.md", "CHANGELOG.md"):
        if VERSION.encode() not in git("show", ":" + p):
            problems.append("update " + p)
    if git("show", ":connector/model.yml").count(MODEL.encode()) != 2:
        problems.append("check default execution model")
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"Index checked: {len(paths)} allowlisted files for {VERSION}")


if __name__ == "__main__":
    audit()
