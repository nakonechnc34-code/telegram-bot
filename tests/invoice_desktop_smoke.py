"""Portable interface check with the same Tk widget, optional real loopback lab."""
from base64 import b64encode
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from uuid import uuid4

from tests.invoice_examples import DIR,SAMPLES,transcript
from utils.invoice_bridge.contract import SETS,THREE,BOUND,encode,validate
from utils.invoice_bridge.client import Bridge,Store,Loopback
from utils.invoice_bridge.panel import Panel


class TestServer:
    def __init__(self):
        self.sha=next(k for k,v in SETS.items() if v==THREE)
        self.job=dict(job_id=str(uuid4()),lease=str(uuid4()),restaurant=BOUND,sha256=self.sha,linked=False)
        self.count=0

    def request(self,op,body):
        if op=="take":
            return {"job":self.job,"images":[b64encode(v).decode() for v in SAMPLES[self.sha]]}
        assert body["job_id"]==self.job["job_id"] and body["lease"]==self.job["lease"]
        if op=="received":
            return {"received":True}
        assert op=="review" and body["pages"]==transcript(THREE)
        self.count+=1
        return {"receipt":hashlib.sha256(encode(body)).hexdigest()}


class TestProtection:
    def __init__(self):
        self.data={}

    def __call__(self,data,decrypt):
        if decrypt:
            return self.data[data]
        token=uuid4().bytes
        self.data[token]=data
        return token


def run(root,bridge,view=None,output=None):
    errors=[]
    root.report_callback_exception=lambda t,e,b:errors.append(e)
    view=view or Panel(root,bridge)
    def pump():
        root.update_idletasks()
        root.update()
        if errors:
            raise errors[0]
    def press(name):
        widget=view.controls[name]
        assert widget.winfo_ismapped() and str(widget["state"])=="normal",name
        widget.invoke()
        until=time.monotonic()+15
        pump()
        while view.busy:
            assert time.monotonic()<until
            time.sleep(.02)
            pump()
        pump()
    def shot(name):
        if not output:
            return
        from PIL import ImageGrab
        x,y=view.winfo_rootx(),view.winfo_rooty()
        ImageGrab.grab(bbox=(x,y,x+view.winfo_width(),y+view.winfo_height())).save(output/(name+".png"))

    pump()
    press("get")
    assert view.item and view.item["phase"]=="review",view.notice.get()
    sample=transcript(SETS[view.item["job"]["sha256"]])
    assert not any(view.marks)
    assert all(not x.get() for x in view.vars.values())
    with patch("tkinter.messagebox.askyesno",return_value=True) as consent:
        for i,p in enumerate(sample):
            for k,v in view.vars.items():
                v.set(p[k])
            view.lines.insert("1.0","\n".join(";".join(r) for r in p["rows"]))
            pump()
            if i==0:
                consent.return_value=False
                press("mark")
                assert not any(view.marks)
                consent.return_value=True
                press("zoom")
                press("zoom")
            press("mark")
            assert view.marks[i],view.notice.get()
            if i+1<len(sample):
                press("next")
        assert all(view.marks)
        view.vars["date"].set("31.02.2026")
        assert not view.marks[-1] and str(view.controls["return"]["state"])=="disabled"
        view.vars["date"].set(sample[-1]["date"])
        press("mark")
        press("save")
        press("back")
        press("open")
        assert not any(view.marks) and view.vars["date"].get()==sample[0]["date"]
        view.geometry("975x640+0+0")
        pump()
        for i,p in enumerate(sample):
            if i:
                press("next")
            press("mark")
            assert view.marks[i]
        press("compare")
        assert "учебные копии" in view.notice.get(),view.notice.get()
        shot("compact")
        view.geometry("1180x800+0+0")
        pump()
        shot("review")
        consent.return_value=False
        press("return")
        assert view.item["phase"]=="review"
        consent.return_value=True
        press("return")
        assert bridge.store.records()[0]["phase"]=="returned",view.notice.get()
        press("open")
        assert "запрещён" in view.notice.get()
    print("PASS Tk controls, edits, reload clears approvals, explicit return",len(sample),"pages",flush=True)


def main(real_http=False):
    with tempfile.TemporaryDirectory() as folder:
        root=tk.Tk()
        root.withdraw()
        try:
            if os.name=="nt":
                from tests.invoice_win_protect import protect
            else:
                protect=TestProtection()
            store=Store(Path(folder),protect)
            wire=Loopback() if real_http else TestServer()
            bridge=Bridge(store,wire,DIR)
            run(root,bridge)
            again=Store(Path(folder),protect).records()
            assert len(again)==1 and again[0]["phase"]=="returned"
            assert "Учебная".encode() not in store.path.read_bytes()
            if not real_http:
                assert wire.count==1
            print("PASS reopen",sys.platform,"DPAPI" if os.name=="nt" else "test protection")
        finally:
            root.destroy()


if __name__=="__main__":
    main(sys.argv[1:]==["--loopback"])
