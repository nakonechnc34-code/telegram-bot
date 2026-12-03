"""Synthetic report only: no employee identities, real restaurant data or photographs."""
from datetime import datetime, timezone
from pathlib import Path
import shutil
import subprocess

from routes.control import report_sections
from routes.control_operational import build_report
from routes.control_operational_pdf import render_operational_pdf


def fixture(long=False):
    at=datetime(2026,11,29,12,tzinfo=timezone.utc)
    questions=[{"text":"Внешний вид и униформа","type":"yes_no_na","weight":1,"critical":True},
               {"text":"Время обслуживания","type":"yes_no_na","weight":1}]
    if long:
        questions += [{"text":f"Проверка контрольного пункта {i+1}","type":"yes_no_na","weight":1}
                      for i in range(60)]
    definition={"title":"Гостевой визит","sections":[{"title":"Сервис","questions":questions}]}
    answers={"0:0":{"value":"no","comment":"Тестовый комментарий <без HTML>."},
             **{f"0:{i}":"yes" for i in range(1,len(questions))}}
    if long:answers["0:0"]["comment"]="Длинный комментарий для проверки переноса. "*90
    sections=report_sections(definition,answers,{"0:0":"1"})
    row={"id":42,"restaurant_name":"Тестовый ресторан","score":50,"completed_at":at,
         "due_at":at,"version":1}
    task={"id":2,"question_key":"0:0","status":"in_progress","due_at":at,"overdue":True,
          "after_photo_ids":[]}
    return build_report(row,definition,sections,[{"completed_at":at,"score":50}],[task],at,include_correction_summary=False)


def test_pdf_renderer_creates_a4_with_cyrillic_and_explicit_missing_data(tmp_path):
    data=fixture()
    pdf=render_operational_pdf(data)
    assert pdf.startswith(b"%PDF-") and b"%%EOF" in pdf[-100:]
    sample=tmp_path/"report.pdf"
    sample.write_bytes(pdf)
    if shutil.which("pdftotext"):
        extracted=subprocess.check_output(["pdftotext","-layout",str(sample),"-"],text=True)
        for label in ("Гостевой визит","Динамика и сравнение","Нарушения","Полные результаты",
                      "Подтверждение проверки",
                      "Нет данных","Откройте онлайн-версию отчёта","Аудитор: личность скрыта"):
            assert label in extracted
        assert "<без HTML>" in extracted
        assert "OPERATIONAL 3.0 / 05 из 05" in extracted
        for label in ("Контроль устранения", "Статусы корректирующих задач", "Просрочено", "Часть сведений об устранении"):
            assert label not in extracted
    if shutil.which("pdfinfo"):
        info=subprocess.check_output(["pdfinfo",str(sample)],text=True)
        assert "595.28 x 841.89 pts" in info
    folder=Path("artifacts/operational-report")
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"synthetic-report.pdf").write_bytes(pdf)
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm","-r","110","-png",str(sample),str(folder/"page")],check=True)


def test_pdf_renderer_paginates_long_comments_and_checklists(tmp_path):
    pdf=render_operational_pdf(fixture(long=True))
    sample=tmp_path/"long.pdf"
    sample.write_bytes(pdf)
    assert pdf.startswith(b"%PDF-")
    if shutil.which("pdftotext"):
        text=subprocess.check_output(["pdftotext",str(sample),"-"],text=True)
        assert "Проверка контрольного пункта 60" in text
        # Count both ends of each phrase independently: line breaks may separate words.
        assert text.count("Длинный") == 180
        assert text.count("комментарий") == 180
        assert text.count("переноса.") == 180
        assert "Подтверждение проверки" in text
        assert text.count("OPERATIONAL 3.0 /")>5


def test_pdf_renderer_populated_network_and_repeat_analysis(tmp_path):
    from datetime import timedelta
    data=fixture()
    at=datetime.fromisoformat(data["completed_at"])
    data["history"]=[{"completed_at":(at-timedelta(days=7*(4-i))).isoformat(),"score":score}
                     for i,score in enumerate((75,80,40,50,50))]
    data["previous_score"]=50
    data["delta_pp"]=0
    data["network_comparison"]={"rank":2,"scored_restaurants":3,"checked_restaurants":3,
        "average_score":65,"delta_pp":-15,
        "sections":[{"index":0,"average_score":65,"sample_count":3}]}
    data["violations"][0]["repeat"]={"previous_failed":True,"consecutive":2,"lower_bound":False,"prior_checks":4}
    data["repeat_analysis"]={"repeat_count":1}
    pdf=render_operational_pdf(data)
    path=tmp_path/"analytics.pdf"
    path.write_bytes(pdf)
    if shutil.which("pdftotext"):
        extracted=subprocess.check_output(["pdftotext","-layout",str(path),"-"],text=True)
        for label in ("2 из 3","65%","-15 п.п.","2 подряд","80%"):
            assert label in extracted
    folder=Path("artifacts/operational-report")
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"synthetic-analytics.pdf").write_bytes(pdf)
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm","-r","110","-png",str(path),str(folder/"analytics")],check=True)


def test_pdf_embeds_only_referenced_evidence_and_removes_metadata(tmp_path):
    from io import BytesIO
    from PIL import Image, PngImagePlugin
    from routes.control_operational_pdf import prepare_evidence
    def photo(color):
        out=BytesIO()
        meta=PngImagePlugin.PngInfo()
        meta.add_text("Author","PRIVATE-CI-IDENTITY")
        Image.new("RGB",(320,200),color).save(out,format="PNG",pnginfo=meta)
        return out.getvalue()
    data=fixture()
    data["violations"][0]["correction"]["after_photo_ids"]=["1","2"]
    raw={("before","1"):photo("#b76d42"),("after","1"):photo("#32965c"),
         ("after","2"):photo("blue"),("before","999"):photo("yellow")}
    prepared=prepare_evidence(raw)
    assert prepared[("before","1")].getSize()==(320,200)
    assert not prepare_evidence({("before","1"):b"not an image"})
    pdf=render_operational_pdf(data,raw)
    assert b"PRIVATE-CI-IDENTITY" not in pdf
    path=tmp_path/"evidence.pdf"
    path.write_bytes(pdf)
    if shutil.which("pdfimages"):
        # Original appears in violation and checklist only; correction photos are excluded.
        lines=subprocess.check_output(["pdfimages","-list",str(path)],text=True).splitlines()[2:]
        assert len(lines)==2, lines
    if shutil.which("pdftotext"):
        txt=subprocess.check_output(["pdftotext","-layout",str(path),"-"],text=True)
        assert "Ещё фото: 1" not in txt and "Просрочено" not in txt
    folder=Path("artifacts/operational-report")
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"synthetic-evidence.pdf").write_bytes(pdf)
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm","-r","110","-png",str(path),str(folder/"evidence")],check=True)


def test_pdf_qr_decodes_to_canonical_credential_free_report(tmp_path):
    from routes.control_operational import report_url
    import pytest
    assert report_url(42)=="https://wokkeruser.ru/control/operational#id=42"
    for value in (0,-1,True,"42",2**63):
        with pytest.raises(ValueError):
            report_url(value)
    data=fixture()
    data["online_url"]="https://invalid.example/attacker?token=secret"
    pdf=render_operational_pdf(data)
    path=tmp_path/"qr.pdf"
    path.write_bytes(pdf)
    assert b"invalid.example" not in pdf and b"token=secret" not in pdf
    assert b"https://wokkeruser.ru/control/operational#id=42" in pdf
    if not shutil.which("zbarimg") or not shutil.which("pdftoppm"):
        pytest.skip("QR raster decoder tools unavailable")
    prefix=tmp_path/"qrpage"
    subprocess.run(["pdftoppm","-r","200","-png",str(path),str(prefix)],check=True)
    decoded=[]
    for page in sorted(tmp_path.glob("qrpage-*.png")):
        result=subprocess.run(["zbarimg","--quiet","--raw",str(page)],capture_output=True,text=True)
        if result.returncode==0:
            decoded.extend(result.stdout.splitlines())
    assert decoded==[report_url(42)]


def test_pdf_reference_density_review(tmp_path):
    """Comparable section and evidence density, using synthetic data only."""
    from datetime import timedelta
    from io import BytesIO
    from PIL import Image, ImageDraw
    at=datetime(2026,11,29,12,tzinfo=timezone.utc)
    titles=["Сервис","Продукт","Чистота и исправное состояние"]
    definition={"title":"Гостевой визит","sections":[]}
    answers={}
    photo_keys={}
    evidence={}
    failed={"0:0","1:3","2:1"}
    pictures=["0:0","0:3","0:5","1:0","1:2","1:3","2:0","2:1"]
    for i,(title,count) in enumerate(zip(titles,(11,4,3))):
        section={"title":title,"questions":[]}
        for j in range(count):
            key=f"{i}:{j}"
            section["questions"].append({"text":f"Контрольный пункт {i+1}.{j+1}. Соблюдение стандарта работы ресторана.","type":"yes_no_na","weight":1,"critical":key=="0:0"})
            answers[key]={"value":"no" if key in failed else "na" if key=="2:2" else "yes",
                "comment":"Демонстрационное замечание для проверки отображения текста." if key in failed else "Подтверждение выполнения стандарта." if j%3==0 else ""}
        definition["sections"].append(section)
    for n,key in enumerate(pictures,1):
        photo_keys[key]=str(n)
        buf=BytesIO()
        img=Image.new("RGB",(480,320),"#e2e8ef")
        draw=ImageDraw.Draw(img)
        draw.rectangle((50,50,430,270),outline="#627184",width=5)
        draw.text((70,70),f"SYNTHETIC PHOTO {n}",fill="#172330")
        img.save(buf,format="PNG")
        evidence[("before",str(n))]=buf.getvalue()
    sections=report_sections(definition,answers,photo_keys)
    row={"id":42,"restaurant_name":"Тестовый ресторан","score":82.35,"completed_at":at,"due_at":at,"version":1}
    history=[{"completed_at":at-timedelta(days=7*i),"score":score} for i,score in enumerate((82.35,53,88,84,78))]
    tasks=[{"id":i+1,"question_key":key,"status":status,"due_at":at,"overdue":i==0,"after_photo_ids":[]}
           for i,(key,status) in enumerate(zip(sorted(failed),("in_progress","review","closed")))]
    data=build_report(row,definition,sections,history,tasks,at,include_correction_summary=False)
    data["network_comparison"]={"rank":1,"scored_restaurants":16,"checked_restaurants":16,"average_score":59.6,"delta_pp":22.75,
        "sections":[{"index":i,"average_score":avg,"sample_count":16} for i,avg in enumerate((57,76,82))]}
    data["repeat_analysis"]={"repeat_count":2}
    for v in data["violations"][:2]:
        v["repeat"]={"previous_failed":True,"consecutive":2,"lower_bound":False,"prior_checks":4}
    pdf=render_operational_pdf(data,evidence)
    path=tmp_path/"reference-density.pdf"
    path.write_bytes(pdf)
    if shutil.which("pdftotext"):
        txt=subprocess.check_output(["pdftotext","-layout",str(path),"-"],text=True)
        for label in ("2 повторных","18 в чек-листе","1 из 16","59,6%","Подтверждение проверки"):
            assert label in txt
        assert data["summary"]["passed"]+data["summary"]["failed"]==17
        assert "Контрольный пункт 3.3." in txt
        assert txt.count("OPERATIONAL 3.0 /")>=6
        # A section band must not end a page without any question from that section.
        import re
        for page in txt.split("\f"):
            if "Полные результаты" not in page:
                continue
            lines=[line.strip() for line in page.splitlines() if line.strip()]
            for i,line in enumerate(lines):
                match=re.match(r"^(Сервис|Продукт|Чистота и исправное состояние)\s+\d+ из",line)
                if match:
                    prefix={"Сервис":"1.","Продукт":"2.","Чистота и исправное состояние":"3."}[match.group(1)]
                    assert any(l.startswith(prefix) for l in lines[i+1:]), (line,lines)

    folder=Path("artifacts/operational-report")
    folder.mkdir(parents=True,exist_ok=True)
    (folder/"synthetic-reference-density.pdf").write_bytes(pdf)
    if shutil.which("pdftoppm"):
        subprocess.run(["pdftoppm","-r","110","-png",str(path),str(folder/"reference-density")],check=True)


def test_bundled_fonts_render_pending_guest_report_without_system_fonts(monkeypatch, tmp_path):
    from routes import control_operational_pdf as renderer
    from reportlab.pdfbase import pdfmetrics
    expected = Path(renderer.__file__).resolve().parents[1] / "assets" / "report-fonts"
    calls = []
    original = renderer.TTFont
    def load_font(name, filename):
        path = Path(filename)
        assert path.parent == expected and path.is_file()
        calls.append(name)
        return original(name, filename)
    registered = pdfmetrics.getRegisteredFontNames
    monkeypatch.setattr(pdfmetrics, "getRegisteredFontNames", lambda: [n for n in registered() if n not in ("OpR", "OpB", "OpS")])
    monkeypatch.setattr(renderer, "TTFont", load_font)
    data = fixture()
    data["privacy_pending"] = True
    data["review_required"] = True
    for section in data["sections"]:
        for item in section["items"]:
            item["comment"] = ""
            item["photo_id"] = None
            item["photo_ids"] = []
    for violation in data["violations"]:
        violation["comment"] = ""
        violation["before_photo_id"] = None
        violation["before_photo_ids"] = []
    pdf = renderer.render_operational_pdf(data)
    assert calls == ["OpR", "OpB", "OpS"]
    assert pdf.startswith(b"%PDF-") and b"%%EOF" in pdf[-100:]
    path = tmp_path / "pending.pdf"
    path.write_bytes(pdf)
    if shutil.which("pdftotext"):
        txt = subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True)
        assert "Гостевой визит" in txt
        assert "конфиденциальности" in txt
        assert "Тестовый комментарий" not in txt


def test_pdf_embeds_more_than_five_gallery_photos(tmp_path, monkeypatch):
    """Every original is present in violations and details."""
    from collections import Counter
    from io import BytesIO
    from PIL import Image
    from routes import control_operational_pdf as renderer
    data = fixture()
    ids = [str(n) for n in range(1, 9)]
    item = data["sections"][0]["items"][0]
    item["photo_ids"] = ids
    data["violations"][0]["before_photo_ids"] = ids
    data["photo_count"] = len(ids)
    raw = {}
    for n, pid in enumerate(ids, 1):
        output = BytesIO()
        Image.new("RGB", (120+n, 80+n), (n*28, 100, 150)).save(output, format="PNG")
        raw[("before", pid)] = output.getvalue()
    calls = []
    original = renderer.Layout.photo

    def track(self, x, y, w, h, kind, pid):
        if self.total and kind == "before" and pid:
            assert (kind, str(pid)) in self.evidence
            assert x >= 0 and y >= 0 and x+w <= renderer.W and y+h <= 785
            calls.append(str(pid))
        return original(self, x, y, w, h, kind, pid)

    monkeypatch.setattr(renderer.Layout, "photo", track)
    pdf = renderer.render_operational_pdf(data, raw)
    assert pdf.startswith(b"%PDF-")
    assert Counter(calls) == Counter({pid: 2 for pid in ids})
    path = tmp_path / "five-photo-gallery.pdf"
    path.write_bytes(pdf)
    if shutil.which("pdfimages"):
        lines = subprocess.check_output(["pdfimages", "-list", str(path)], text=True).splitlines()[2:]
        dimensions = Counter((int(line.split()[3]), int(line.split()[4])) for line in lines)
        assert dimensions == Counter({(120+n, 80+n): 2 for n in range(1, 9)})
    folder = Path("artifacts/operational-report")
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "synthetic-five-photo-gallery.pdf").write_bytes(pdf)
