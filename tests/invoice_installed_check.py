"""Used only by the installer --selftest under an isolated temporary Windows profile."""
from pathlib import Path
import tempfile
import tkinter as tk
from unittest.mock import patch


def exercise(*,portable=False,output=None):
    from wokker_gui import App
    from invoice_bridge.desktop_smoke import TestServer,TestProtection,run
    from invoice_bridge.client import Store,local_store
    from invoice_bridge.recognition import recognize
    from invoice_bridge.examples import SAMPLES,DIR
    root=tk.Tk()
    try:
        app=App(root,seed=False)
        root.update()
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp),TestProtection()) if portable else local_store()
            fake=TestServer()
            with patch("invoice_bridge.panel.local_store",return_value=store),patch("invoice_bridge.panel.Loopback",return_value=fake):
                next(b for b in app.widgets if isinstance(b,tk.Button) and b["text"]=="Обмен с WOKKER").invoke()
                root.update()
                window=app.exchange
                assert window.winfo_exists() and not store.records()
                run(root,window.bridge,window,output)
                assert fake.count==1 and store.records()[0]["phase"]=="returned"
        if not portable:
            for images in SAMPLES.values():
                passes,candidates=recognize(images)
                assert len(passes)==len(images) and all(len(p)==4 for p in passes)
                print("WinRT",len(images),"pages",bool(candidates),"strict proposals, 0 automatic approvals")
        print("PASS 0.9.1 launcher UI and synthetic roundtrip with simulated server")
    finally:
        root.destroy()
