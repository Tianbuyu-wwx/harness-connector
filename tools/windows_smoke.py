# SPDX-License-Identifier: MIT
"""Run from the installed interpreter, against disposable fixture profiles only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tomllib

import yaml

APP = Path(sys.executable).resolve().parents[1]
HOME = Path(os.environ["HC_HOME"])
sys.path.insert(0, str(APP))
from connector import VERSION


def rpc(cfg, name, args=None):
    assert Path(cfg["command"]).samefile(sys.executable)
    assert Path(cfg["args"][4]).resolve().is_relative_to(APP)
    requests = [
        dict(id=1, method="initialize", params={"protocolVersion": "2025-11-25"}),
        dict(method="notifications/initialized"),
        dict(id=2, method="tools/list"),
        dict(id=3, method="tools/call", params={"name": name, "arguments": args or {}})]
    data = "".join(json.dumps(dict(jsonrpc="2.0", **m)) + "\n" for m in requests)
    result = subprocess.run([cfg["command"], *cfg["args"]], input=data, capture_output=True,
                            encoding="utf8", timeout=30, check=True, cwd=HOME)
    init, tools, reply = [json.loads(row)["result"] for row in result.stdout.splitlines()]
    assert init["serverInfo"]["version"] == VERSION
    assert name in {t["name"] for t in tools["tools"]} and not reply.get("isError")
    return json.loads(reply["content"][0]["text"])


def check_window():
    import time
    import psutil
    import win32gui
    import win32process
    import win32con
    app = subprocess.Popen([str(APP / "python/pythonw.exe"), "-I", "-B", "-X", "utf8",
                            str(APP / "desktop/workbench.py"), "--setup"], cwd=APP)
    windows = []
    try:
        def find(hwnd, _):
            if (win32gui.IsWindowVisible(hwnd) and win32process.GetWindowThreadProcessId(hwnd)[1] == app.pid
                    and win32gui.GetWindowText(hwnd) == "三端工作台"):
                windows.append(hwnd)
            return True
        started = time.monotonic()
        deadline = started + 25
        while app.poll() is None and not windows and time.monotonic() < deadline:
            win32gui.EnumWindows(find, None)
            time.sleep(.25)
        assert windows, "No desktop window"
        print("Native window detection seconds (250 ms poll)", round(time.monotonic()-started,3))
        assert any(Path(m.path).name.lower() == "qwindows.dll" and Path(m.path).is_relative_to(APP)
                   for m in psutil.Process(app.pid).memory_maps())
        win32gui.PostMessage(windows[0], win32con.WM_CLOSE, 0, 0)
        assert app.wait(15) == 0
        print("Native pythonw window loaded its own qwindows.dll and closed cleanly")
    finally:
        if app.poll() is None:
            app.terminate()
            app.wait(10)


def check():
    assert sys.flags.isolated
    assert all(Path(p).resolve().is_relative_to(APP) for p in sys.path)
    assert (APP / "Harness Connector.lnk").is_file()
    status = json.loads((HOME / "registration/status.json").read_text("utf8"))
    assert set(status.values()) == {"ready"}, status
    codex = tomllib.loads((Path(os.environ["CODEX_HOME"]) / "config.toml").read_text("utf8"))["mcp_servers"]
    assert codex["example"]["command"] == "keep"
    assert rpc(codex["harness_connector"], "connector_status")["version"] == VERSION
    cfg = yaml.safe_load((Path(os.environ["HERMES_HOME"]) / "config.yaml").read_text("utf8"))
    assert cfg["mcp_servers"]["example"]["command"] == "keep"
    clients = {"codex": codex["harness_workbench"], "hermes": cfg["mcp_servers"]["harness_workbench"]}
    for profile in ("desktop", "acp"):
        path = Path(os.environ["DSH_HOME"]) / "profiles" / profile / "cordis.patch.yml"
        items = [i for patch in yaml.safe_load(path.read_text("utf8")) for i in patch["insert"]
                 if i["id"] == "mcp-harness-workbench"]
        assert len(items) == 1 and items[0]["name"] == "@deepseek-ai/dsh-mcp-client"
        clients[profile] = items[0]["config"]
    for key, item in clients.items():
        result = rpc(item, "project_list")
        assert result["client"] == (key if key in ("codex", "hermes") else "dsh")
    print("Core and four client profiles passed real stdio handshakes", flush=True)
    task = rpc(clients["hermes"], "task_create", dict(project="inbox", rev=1, to="dsh", mode="manual",
                title="Demo", goal="Count the unique records", criteria="Include the count"))["task"]
    for action, note in (("accept", "Start"), ("progress", "Checking"), ("finish", "Unique = 5")):
        args = dict(id=task["id"], rev=1, version=task["version"], action=action, note=note)
        if action == "progress":
            args.update(pct=60, next_step="Compare")
        if action == "finish":
            out = subprocess.check_output([sys.executable, "-I", "-B", str(APP / "examples/check_batch.py")])
            assert b"Unique papers = 5" in out
            args["evidence"] = out.decode("utf8").strip()
        task = rpc(clients["desktop"], "task_update", args)["task"]
        if action == "progress":
            assert rpc(clients["codex"], "task_get", {"id": task["id"]})["task"]["pct"] == 60
    receipt = rpc(clients["hermes"], "task_wait", dict(id=task["id"], seconds=0))
    assert receipt["state"] == "done" and receipt["result"] == "Unique = 5"
    assert receipt["review_state"] == "pending"
    rpc(clients["hermes"], "task_review", dict(id=task["id"], rev=1, version=task["version"],
        round=receipt["round"], decision="approve", checks="Measured 5 unique papers", note="Checked",
        request_id="smoke-"+task["id"]))
    assert rpc(clients["desktop"],"task_get",dict(id=task["id"]))["review_state"]=="approved"
    demo=subprocess.check_output([sys.executable,"-I","-B","-X","utf8",str(APP/"examples/continuity_demo.py")])
    assert b"0 calls" in demo
    if os.environ.get("HC_TEST_PREVIOUS"):
        legacy=rpc(clients["codex"],"task_list",dict(state="done",search="Demo ·"))
        assert legacy["tasks"]
        if os.environ.get("HC_TEST_PREVIOUS")=="legacy":
            assert any(t["review_state"]=="legacy" for t in legacy["tasks"])
            assert len(list((HOME/"workbench").glob("before-08-*/manifest.json")))==1
        print("Previous installer task preserved.")
    print("Hermes -> DSH, Codex progress read, receipt, review and offline resumption verified", flush=True)
    if os.environ.get("QT_QPA_PLATFORM") == "windows":
        check_window()
    sys.path[:0] = [str(APP / "workbench"), str(APP / "desktop/ui4")]
    import itertools
    import connections
    import center
    import peers
    import setup_peers
    profile = HOME / "oc test/opencode.jsonc"
    os.environ["OPENCODE_CONFIG"] = str(profile)
    from unittest.mock import patch
    with patch.object(connections, "candidates", return_value=iter([APP])):
        preview = setup_peers.scan(HOME)
    assert preview["opencode"]["state"] == "missing"
    assert all(preview[k]["state"]=="ready" for k in clients)
    with patch.object(connections, "candidates", side_effect=lambda:iter([APP])):
        checked=setup_peers.apply(HOME,list(preview.values()))
    assert len(checked)==5 and all("服务可用" in v for v in checked.values()),checked
    print("Five configuration slots probed via setup with no model",flush=True)
    cmd = json.loads(profile.read_text("utf8"))["mcp"]["harness_workbench"]["command"]
    clients["opencode"] = dict(command=cmd[0], args=cmd[1:])
    clients["dsh"] = clients["acp"]
    assert "opencode" in connections.probe("opencode")
    assert setup_peers.scan(HOME)["opencode"]["reply"] is None
    for key in ("codex","opencode","hermes","dsh"):
        answer=rpc(clients[key],"connection_status")
        assert answer["client"]==key and answer["version"]==VERSION
    assert setup_peers.scan(HOME)["opencode"]["reply"]["version"]==VERSION
    for a, b in itertools.permutations(("opencode","codex","dsh","hermes"), 2):
        t = rpc(clients[a], "task_create", dict(project="inbox", rev=1, to=b, mode="manual",
                title="Index", goal="Deduplicate", criteria="Count"))["task"]
        ctx = rpc(clients[b], "task_context", dict(id=t["id"]))
        assert ctx["accept"]["id"] == t["id"] and ctx["owner"] == b
        for action in ("accept","finish"):
            t = rpc(clients[b], "task_update", dict(id=t["id"], rev=1, version=t["version"],
                    action=action, note="Checked", evidence="P03 repeated"))["task"]
        ctx = rpc(clients[a], "task_context", dict(id=t["id"]))
        assert ctx["result"] == "Checked" and ctx["evidence"] == "P03 repeated"
        receipt = rpc(clients[a], "task_wait", dict(id=t["id"], seconds=0))
        rpc(clients[a], "task_review", dict(id=t["id"], rev=1, version=t["version"], round=receipt["round"],
            decision="approve", checks="Duplicate confirmed", note="Checked", request_id="matrix-"+t["id"]))
        assert rpc(clients[b],"task_get",dict(id=t["id"]))["review_state"]=="approved"
    assert not rpc(clients["opencode"],"worker_status")["started_today"]
    connections.change("opencode", profile, True)
    assert not profile.exists()
    print("12 directed manual round trips, two DSH profiles, zero model jobs", flush=True)
    import executors
    from unittest.mock import patch
    import adapter
    with center.connect(write=True) as c:
        peers.register(c, "localtest", "Loopback")
        executors.save(c, "localtest", "example", "http://127.0.0.1:8000/v1/chat/completions", enabled=True)
        cfg = executors.profile(c, "localtest")
        executors.bind(c, -1, "localtest", "user", None)
        assert executors.resolve(c, -1, "localtest") == cfg
    answer = json.dumps(dict(status="done", answer="5", evidence="six minus one"))
    with patch("executors.request", return_value=answer) as mocked:
        assert adapter.execute("localtest", dict(__executor=cfg, __request=-1))["answer"] == "5"
        mocked.assert_called_once()
    import budget
    with center.connect(write=True) as c:
        budget.set_limit(c,"project","inbox",0,True)
        assert not budget.recommend(center,c,"inbox",auto=True)[0]
        assert budget.meter(c,"project","inbox")== (0,0,1)
    from PyQt5.QtWidgets import QApplication, QLabel
    from PyQt5.QtTest import QTest
    import view
    sys.argv = ["workbench.py", "--setup"]
    app = QApplication(["Smoke"])
    view.setup(app)
    board = view.Board(view.DB, task["id"])
    board.show()
    QTest.qWait(400)
    assert board.isVisible() and board.cur["task"]["id"] == task["id"]
    assert any("DSH ACP" in label.text() for label in board.findChildren(QLabel))
    assert board.grab().save(str(HOME / "window.png"))
    from connections_ui import Manager
    manager = Manager(board)
    manager.pick.setCurrentIndex(manager.pick.findData("opencode"))
    assert manager.key.text() == "opencode"
    manager.close()
    from home_ui import Home, Archive
    board.home()
    QTest.qWait(90)
    quick = board.quick
    quick.editor.setPlainText("P01\tP03\nP02\tP04\nP03\tP05")
    quick.go.click()
    assert quick.output == "P01\nP02\nP03\nP04\nP05"
    quick.mode.setCurrentIndex(quick.mode.findData("smart"))
    quick.editor.setPlainText("对比\nA1\tA2\nA2\tA3")
    quick.go.click()
    assert "仅 A 1" in quick.summary.text() and "两批都有 1" in quick.summary.text()
    quick.editor.setPlainText("交给 Hermes 检查")
    assert quick.plan[:2] == ("manual", "hermes")
    quick.go.click()
    sample_task=board.cur["task"]
    for action in ("accept","finish"):
        sample_task=rpc(clients["hermes"], "task_update", dict(id=sample_task["id"],rev=1,
            version=sample_task["version"],action=action,note="Checked",evidence="P03 repeated"))["task"]
    board.reset(sample_task["id"])
    assert board.primary.text().strip()=="收下"
    board.primary.click()
    assert board.cur["review_state"]=="adopted" and board.cur["verification_state"]=="reported"
    board.primary.click()
    assert board.cur["review_state"]=="pending"
    board.revisebtn.click()
    board.revisionDialog.note.setText("Add a reference")
    board.revisionDialog.note.returnPressed.emit()
    assert board.cur["task"]["id"]==sample_task["id"] and board.cur["task"]["next_step"]=="Add a reference"
    print("Adopt, undo and return tested on the same task")
    board.task_board()
    print("Quick page local lists passed without a model")
    welcome = Home(board)
    welcome.show()
    welcome.demo.click()
    QTest.qWait(250)
    assert board.cur["task"]["title"].startswith("离线示例")
    assert board.cur["review_state"] == "pending"
    archive = Archive(board)
    assert archive.list.count() > 0
    archive.close()
    from flows_ui import Workflow
    flow = Workflow(board)
    flow.new()
    flow.act("start")
    first = flow.rows[0]["task"]
    assert first and flow.rows[0]["status"]=="执行中"
    flow.act("pause")
    flow.close()
    reopened = Workflow(board)
    assert reopened.rows[0]["task"] == first and reopened.pause.text()=="继续"
    reopened.close()
    import artifacts
    from artifacts_ui import Evidence
    sample = HOME / "proof.csv"
    sample.write_bytes(b"id,count\na,5")
    with center.connect(write=True) as c:
        n = artifacts.propose(c,"inbox",sample)
        artifacts.decide(c,n,True)
    panel = Evidence(board)
    assert panel.rows[0]["current"]=="已采纳"
    sample.write_bytes(b"id,count\na,6")
    panel.refresh()
    assert panel.rows[0]["current"]=="内容已变化"
    panel.close()
    import recovery
    from recovery_ui import Recovery
    page = Recovery(board)
    assert VERSION in page.windowTitle()
    page.close()
    profiles = recovery.local_profiles(HOME)
    profiles.pop("opencode",None)
    snapshot = recovery.snapshot(HOME,profiles)
    target, saved = recovery.restore(HOME,snapshot,profiles)
    assert recovery.diagnostics(target)["tasks"] == recovery.diagnostics(HOME)["tasks"]
    assert recovery.diagnostics(target)["paused"]
    assert saved!=snapshot and not (target/"profiles").exists()
    print("Trial migration, isolated recovery, paused copy and preserved live data verified")
    board.close()
    app.processEvents()
    print("Installed desktop and first-run banner rendered", VERSION, flush=True)


if __name__ == "__main__":
    check()
