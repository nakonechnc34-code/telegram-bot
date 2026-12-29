"""Used only by the installer --selftest under an isolated temporary Windows profile."""
from pathlib import Path
import tempfile
import tkinter as tk
from unittest.mock import patch


def exercise(*,portable=False,output=None):
    from wokker_gui import App
    from invoice_bridge.desktop_smoke import TestServer,TestProtection,DropAfterCommit,run
    from invoice_bridge.client import Store,local_store
    from invoice_bridge.recognition import recognize
    from invoice_bridge.examples import SAMPLES,DIR
    strict_examples()
    root=tk.Tk()
    try:
        app=App(root,seed=False)
        root.update()
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(Path(tmp),TestProtection()) if portable else local_store()
            fake=TestServer()
            with patch("invoice_bridge.panel.local_store",return_value=store),patch("invoice_bridge.panel.Loopback",return_value=DropAfterCommit(fake)):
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
        print("PASS 0.9.2 launcher UI and synthetic roundtrip with simulated server")
    finally:
        root.destroy()


def strict_examples():
    """Exercise the packaged parser without faking a native OCR pass or returning any fields."""
    from invoice_bridge.examples import SAMPLES,transcript
    from invoice_bridge.contract import SINGLE,THREE,SETS,validate
    from invoice_bridge.recognition import assess
    for sha,group in SETS.items():
        if group not in (SINGLE,THREE):
            continue
        pages=transcript(group)
        number=1
        replies=[]
        for p in pages:
            lines=[f"Накладная № {p['number']} от {p['date']}", "Поставщик: "+p["supplier"]]
            if p["warehouse"]:
                lines.append("Склад: "+p["warehouse"])
            lines.append(f"Лист {p['index']}/{p['count']}")
            if p["carry"]:
                lines.append("Перенос: "+p["carry"])
            columns=["Артикул","Наименование","Фасовка","Единица","Количество","Цена","Сумма"]
            if group==SINGLE:
                lines+=["   ".join(columns),"    ".join(p["rows"][0])]
            else:
                lines.append("№;"+";".join(columns))
                for row in p["rows"]:
                    lines.append(str(number)+";"+";".join(row))
                    number+=1
            lines.append("Итого по листу: "+p["subtotal"])
            if p["running"]:
                lines.append("Итого с начала: "+p["running"])
            if p["total"]:
                lines.append("Итого: "+p["total"])
            replies.append([lines.copy() for _ in range(4)])
        _,candidate=assess(SAMPLES[sha],replies,group)
        assert candidate and validate(candidate,group)==validate(pages,group)
        replies[0][3][0]=replies[0][3][0].replace("№","N2")
        assert assess(SAMPLES[sha],replies,group)[1] is None
        replies[0][3]=[]
        assert assess(SAMPLES[sha],replies,group)[1] is None
        print("PASS strict parser on synthetic text, no WinRT claim",len(group))
