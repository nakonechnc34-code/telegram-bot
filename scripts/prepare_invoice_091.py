"""Private 0.9.0 -> 0.9.2 staging. No downloads or installation. Inputs stay out of git."""
from pathlib import Path
import hashlib
import io
import json
import shutil
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
APP_HASH="edaa6e6eaeb74c200bd3259baf774f13a5277721593b3b178a94980628e133aa"
SRC_HASH="0ed68a37311a5f43fd999877b28f7788dc06319f1fe71c2dc95c56380706b490"
ICON_HASH="0ccf5f0e40afd85d6d420498c628fc4b85f86e99da25ca0ba07ebe8e73b70368"


def require(ok):
    if not ok:
        raise ValueError("Нужны точные архивы сборки 0.9.0 и новая пустая папка.")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def stage(binary,source,out):
    require(not out.exists() and not out.resolve().is_relative_to(ROOT))
    build=source.read_bytes()
    require(sha(build)==SRC_HASH)
    with zipfile.ZipFile(binary) as archive:
        exe=archive.read("Setup-WOKKER-Nakladnye-vNEXT5.exe")
    require(sha(exe)==APP_HASH)
    with zipfile.ZipFile(io.BytesIO(build)) as source_zip:
        meta=json.loads(source_zip.read("PAYLOAD-PROVENANCE.json"))
        start=exe.index(b"PK\x03\x04")
        raw=exe[start:start+meta["bytes"]]
        require(sha(raw)==meta["sha256"])
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            require(z.testzip() is None and len(z.namelist())==meta["files"])
            z.extractall(out/"payload")
        for path in ("Launcher.cs","Setup.cs","pack_vnext5.py","icon-2.ico"):
            source_zip.extract(path,out)
    app=out/"payload"/"app"
    require(sha((out/"icon-2.ico").read_bytes())==sha((app/"assets"/"wokker.ico").read_bytes())==ICON_HASH)
    for name in ("Launcher.cs","Setup.cs"):
        file=out/name
        # Separate install roots, mutex, registry, menu link and user profile.
        code=file.read_text(encoding="utf-8-sig").replace("0.9.0","0.9.2").replace("next5","lab")
        code=code.replace("Next5","Next5Lab092").replace("Gate090","Gate092").replace("vNEXT5","0.9.2 Учебная")
        if name=="Setup.cs":
            code=code.replace('if(!log.Contains("PASS: START UI"))',
                'if(!log.Contains("PASS: START UI")||!log.Contains("PASS 0.9.2 launcher UI"))')
            require('log.Contains("PASS 0.9.2 launcher UI")' in code)
            code=code.replace("dialog.Width=520;dialog.Height=310;",
                "dialog.Icon=System.Drawing.Icon.ExtractAssociatedIcon(Application.ExecutablePath);"
                "dialog.BackColor=System.Drawing.Color.White;dialog.Width=570;dialog.Height=310;")
            code=code.replace("Программа не отправляет документы и не подключена к iiko.",
                "Обмен только с учебным порталом на этом ПК. Учёт выключен.")
            code=code.replace("Установить / обновить","Установить").replace("dialog.Controls.AddRange",
                "install.FlatStyle=FlatStyle.Flat;install.BackColor=System.Drawing.Color.FromArgb(189,32,53);"
                "install.ForeColor=System.Drawing.Color.White;dialog.Controls.AddRange")
        file.write_text(code,encoding="utf-8-sig")
    for name in ("photo_store.py","draft_vault.py","installer_smoke_vnext5.py"):
        file=app/name
        code=file.read_text(encoding="utf-8").replace("IikoAssistantNext5Standalone","IikoAssistantNext5Lab092Standalone")
        if name=="installer_smoke_vnext5.py":
            code=code.replace("            crash_probe()",'''            from invoice_bridge.installed_check import exercise
            exercise()
            crash_probe()''')
        if name=="installer_smoke_vnext5.py":
            require("from invoice_bridge.installed_check import exercise" in code)
        file.write_text(code,encoding="utf-8")
    main=app/"wokker_gui.py"
    code=main.read_text(encoding="utf-8").replace("vNEXT5 / ручные листы · OFF","0.9.2 · учебный обмен")
    code=code.replace("        self.button(20,735,",'''        self.button(20,680,170,40,"Обмен с WOKKER",self.exchange_view,True)
        self.button(20,735,''').replace("    def close(self):",'''    def exchange_view(self):
        from invoice_bridge.panel import open_panel
        open_panel(self)
    def close(self):
        view=getattr(self,"exchange",None)
        if view and view.winfo_exists() and (view.busy or not view.allow_leave()):
            view.lift()
            return''')
    require("def exchange_view" in code and "Обмен с WOKKER" in code)
    main.write_text(code,encoding="utf-8")
    folder=app/"invoice_bridge"
    folder.mkdir()
    for f in (ROOT/"utils"/"invoice_bridge").glob("*.py"):
        shutil.copyfile(f,folder/f.name)
    fixtures=ROOT/"tests"/"fixtures"/"invoice-pages"
    (folder/"samples").mkdir()
    for name in ("01.png","02.png","03.png","single.png","blank.png","sandbox.json"):
        shutil.copyfile(fixtures/name,folder/"samples"/name)
    for src,dst in [("invoice_examples","examples"),("invoice_desktop_smoke","desktop_smoke")]:
        code=(ROOT/"tests"/(src+".py")).read_text(encoding="utf-8")
        code=code.replace("utils.invoice_bridge.","invoice_bridge.").replace("tests.invoice_examples","invoice_bridge.examples")
        code=code.replace('parent/"fixtures"/"invoice-pages"','parent/"samples"')
        code=code.replace("from tests.invoice_win_protect import protect","from photo_store import protect")
        (folder/(dst+".py")).write_text(code,encoding="utf-8")
    shutil.copyfile(ROOT/"tests"/"invoice_installed_check.py",folder/"installed_check.py")
    require(sha((app/"LocalReader.exe").read_bytes())=="69b441c941f327e99afdbfee1400114e85b5af8b25be1c2d9b3b63268f5ffe56")


if __name__=="__main__":
    stage(*(Path(x).resolve() for x in sys.argv[1:]))
