"""Portable interface check with the same Tk widget, optional real loopback lab."""
from base64 import b64encode
import hashlib
from contextlib import contextmanager
import subprocess
from threading import Thread
import os
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch
from uuid import uuid4

from tests.invoice_examples import DIR,SAMPLES,transcript
from utils.invoice_bridge.contract import SETS,THREE,BOUND,BLANK,encode,strict_json
from utils.invoice_bridge.client import Bridge,Store,Loopback
from utils.invoice_bridge.panel import Panel


class TestServer:
    def __init__(self):
        self.sha=next(k for k,v in SETS.items() if v==THREE)
        self.job=dict(job_id=str(uuid4()),lease=str(uuid4()),restaurant=BOUND,sha256=self.sha,linked=False)
        self.count=0
        self.receipt=None

    def request(self,op,body):
        if op=="take":
            return {"job":self.job,"images":[b64encode(v).decode() for v in SAMPLES[self.sha]]}
        assert body["job_id"]==self.job["job_id"] and body["lease"]==self.job["lease"]
        if op=="received":
            return {"received":True}
        if op=="status":
            return {"receipt":self.receipt}
        assert op=="review" and body["pages"]==transcript(THREE)
        self.count+=1
        self.receipt=hashlib.sha256(encode(body)).hexdigest()
        return {"receipt":self.receipt}


@contextmanager
def local_wire(service):
    """Actual HTTPConnection and strict replies with a temporary fixture on IPv4 loopback."""
    from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):
            pass

        def do_POST(self):
            parts=self.path.split("/")
            size=int(self.headers.get("Content-Length","0"))
            if (self.headers.get("Authorization")!="Bearer "+"w"*43 or
                    parts[:-1]!=["","_fixture_worker","invoices"] or not 1<=size<=16384):
                self.send_error(403)
                return
            body=strict_json(self.rfile.read(size))
            data=service.request(parts[-1],body)
            raw=encode(dict(data,fixture=True,posted=False))
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            yield Loopback(server.server_port)
        finally:
            server.shutdown()
            thread.join()


class DropAfterCommit:
    def __init__(self,wire):
        self.wire=wire
        self.calls=[]

    def request(self,op,body):
        self.calls.append(op)
        reply=self.wire.request(op,body)
        if op=="review":
            raise ConnectionResetError("synthetic disconnect")
        return reply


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
    seq=SETS[view.item["job"]["sha256"]]
    if seq==BLANK:
        with patch("tkinter.messagebox.askyesno",return_value=False) as consent:
            press("retake")
            assert view.item and not any(view.marks)
            consent.return_value=True
            press("retake")
            assert bridge.store.records()[0]["phase"]=="uncertain"
            press("resume")
            assert bridge.store.records()[0]["phase"]=="retake"
        print("PASS blank photo, cancelled then explicit rescan without fields")
        return
    sample=transcript(seq)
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
        if isinstance(bridge.transport,DropAfterCommit):
            assert bridge.store.records()[0]["phase"]=="uncertain",view.notice.get()
            shot("disconnected")
            press("resume")
            press("resume")
            assert bridge.transport.calls==["take","received","review","status"]
        assert bridge.store.records()[0]["phase"]=="returned",view.notice.get()
        press("history")
        assert "100" in view.notice.get()
        shot("history")
        press("back")
        shot("queue")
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
            if real_http:
                run(root,Bridge(store,DropAfterCommit(Loopback()),DIR))
            else:
                server=TestServer()
                with local_wire(server) as wire:
                    run(root,Bridge(store,DropAfterCommit(wire),DIR))
                assert server.count==1
                print("PASS loopback HTTP lost review reply, one status, no replay")
            again=Store(Path(folder),protect).records()
            assert len(again)==1 and again[0]["phase"] in ("returned","retake")
            assert "Учебная".encode() not in store.path.read_bytes()
            if os.name=="nt":
                probe=("import sys; sys.path.insert(0,'.'); "
                       "from tests.invoice_win_protect import protect; "
                       "from utils.invoice_bridge.client import Store; "
                       "s=Store(sys.argv[1],protect); "
                       "assert s.records()[0]['phase']==sys.argv[2] and s.events()[0][1]==sys.argv[2]")
                subprocess.run([sys.executable,"-I","-B","-c",probe,folder,again[0]["phase"]],
                               check=True,timeout=20)
                print("PASS fresh process DPAPI reopen")
            print("PASS reopen",sys.platform,"DPAPI" if os.name=="nt" else "test protection")
        finally:
            root.destroy()


if __name__=="__main__":
    main(sys.argv[1:]==["--loopback"])
