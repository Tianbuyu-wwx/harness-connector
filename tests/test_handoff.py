"""Reproduce a four-peer manual handoff with a disconnected reader and revised evidence."""
import os
import sys
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]


class FourPeers(unittest.TestCase):
    def test_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            home=Path(tmp).resolve()
            (home/"workbench").mkdir()
            (home/"workbench/peers.txt").write_text("opencode\nfifth\nsixth\n","utf8")
            subprocess.run([sys.executable,"-I","-B","-X","utf8",str(Path(__file__).resolve()),"exercise"],
                           env=dict(os.environ,HC_HOME=str(home)),cwd=home,check=True,timeout=25)


def exercise():
    sys.path.insert(0,str(ROOT/"workbench"))
    import center as m
    import artifacts
    m.bootstrap()
    t=m.call("user","task_create",dict(project="inbox",rev=1,to="opencode",mode="manual",
        title="Merge two lists",goal="Deduplicate",criteria="Compare rows",materials="A B C / C D E"))["task"]
    key=t["id"]

    def update(who,action,**values):
        nonlocal t
        t=m.call(who,"task_update",dict(id=key,version=t["version"],rev=1,action=action,
                                         note="C repeated",**values))["task"]

    def reject(fn):
        try:
            fn()
        except m.Fault:
            return
        raise AssertionError("Unexpected success")

    assert not m.call("sixth","task_context",dict(id=key))["matched"]
    assert not m.call("user","task_context",dict(project="inbox",search="Other"))["matched"]
    assert m.call("opencode","task_context",dict(id=key))["accept"]["version"]==t["version"]
    for who,dest in [("opencode","codex"),("codex","hermes"),("hermes","dsh")]:
        update(who,"accept")
        prior=t["version"]
        args=dict(id=key,to=dest,next_step="Check result")
        data=m.call(who,"task_context",args)
        assert "A B C" not in str(data) and data["receiver"]["goal"]=="Deduplicate"
        change=data["transfer"]
        reject(lambda:m.call(who,"task_update",dict(change,next_step="Unseen")))
        t=m.call(who,"task_update",change)["task"]
        reject(lambda:m.call(who,"task_update",change))
        result=m.call(dest,"task_get",dict(id=key))
        assert not result.get("materials") and result["task"]["owner"]==dest
        try:
            m.call(who,"task_update",dict(id=key,rev=1,version=prior,action="finish",
                                          note="Late",evidence="Late receipt"))
        except m.Fault:
            pass
        else:
            raise AssertionError("Stale receipt applied")
    for decision in ("return","approve"):
        update("dsh","accept")
        update("dsh","finish",evidence="6 total, 5 unique, C repeated")
        receipt=m.call("user","task_wait",dict(id=key,seconds=0))
        t=m.call("user","task_review",dict(id=key,rev=1,version=t["version"],round=receipt["round"],
            request_id=decision,decision=decision,note="Compare both lists",checks="Verified five unique rows"))["task"]
    t2=m.call("codex","task_create",dict(project="inbox",rev=1,to="opencode",mode="manual",
              title="Second",request_id="second",goal="Collect",criteria="Two refs",materials="Hidden input"))["task"]
    assert len(m.call("user","task_context",dict(project="inbox"))["choices"])==2
    assert m.call("codex","task_context",dict(request_id="second"))["id"]==t2["id"]
    assert not m.call("user","task_context",dict(request_id="second"))["matched"]
    for step in ("accept","finish"):
        t2=m.call("opencode","task_update",dict(action=step,id=t2["id"],rev=1,version=t2["version"],
                   note="Report",evidence="One reference"))["task"]
    query=dict(id=t2["id"],to="hermes",next_step="Add a second reference")
    reject(lambda:m.call("opencode","task_context",query))
    ctx=m.call("codex","task_context",query)
    assert ctx["result"]=="Report" and "Hidden input" not in str(ctx)
    revise=ctx["revise"]
    reject(lambda:m.call("codex","task_review",dict(revise,to="dsh")))
    sent=m.call("codex","task_review",revise)
    assert sent["task"]["owner"]=="hermes" and sent["task"]["id"]==t2["id"]
    assert m.call("codex","task_review",revise)["reused"]
    assert m.call("hermes","task_context",dict(id=t2["id"]))["next_step"]==query["next_step"]
    file=Path.cwd()/"result.csv"
    file.write_bytes(b"id\nA\nB\nC\nD\nE")
    with m.connect(write=True) as c:
        n=artifacts.propose(c,"inbox",file,key)
        artifacts.decide(c,n,True)
    reply=m.call("opencode","task_get",dict(id=key))
    assert reply["review_state"]=="approved" and reply["artifacts"][0]["round"]==receipt["round"]
    file.write_bytes(b"id\nA\nB")
    with m.connect() as c:
        assert artifacts.verify(c,artifacts.list_for(c,"inbox")[0])=="内容已变化"
    assert m.call("sixth","worker_status",{})["started_today"]==0


if __name__=="__main__" and sys.argv[1:]==["exercise"]:
    exercise()
