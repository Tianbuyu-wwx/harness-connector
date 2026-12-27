"""One offline example on the shared board. No worker, model or project permissions."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "workbench")]
import center
import check_batch


def main():
    center.bootstrap()
    rev = center.call("hermes", "project_get", {"project": "inbox"})["rev"]
    created = center.call("hermes", "task_create", dict(
        project="inbox", rev=rev, to="dsh", mode="manual", title="Demo · 核对两批论文的重复编号",
        goal="Count unique papers across two batches.", criteria="Show duplicates and a reproduction command."))
    task = created["task"]
    ident = task["id"]
    print(ident, "Hermes -> DSH (offline demo)")

    def update(action, note, **values):
        nonlocal task
        task = center.call("dsh", "task_update", dict(id=ident, rev=rev, version=task["version"],
                           action=action, note=note, **values))["task"]
        print(task["pct"], task["state"], note)

    update("accept", "Received two batches")
    update("progress", "Comparing paper IDs", pct=60, next_step="Count duplicates")
    total, unique, duplicates = check_batch.check()
    update("finish", f"Total = {total} · Unique = {unique} · Duplicate = {', '.join(duplicates)}",
           evidence="python examples/check_batch.py")
    result = center.call("hermes", "task_wait", dict(id=ident, seconds=0))
    if result["state"] != "done" or result["result"] != task["note"]:
        raise RuntimeError("Missing receipt")
    print("Hermes received:", result["result"])


if __name__ == "__main__":
    main()
