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
    return build_report(row,definition,sections,[{"completed_at":at,"score":50}],[task],at)


def test_pdf_renderer_creates_a4_with_cyrillic_and_explicit_missing_data(tmp_path):
    data=fixture()
    pdf=render_operational_pdf(data)
    assert pdf.startswith(b"%PDF-") and b"%%EOF" in pdf[-100:]
    sample=tmp_path/"report.pdf"
    sample.write_bytes(pdf)
    if shutil.which("pdftotext"):
        extracted=subprocess.check_output(["pdftotext","-layout",str(sample),"-"],text=True)
        for label in ("Гостевой визит","Динамика и сравнение","Нарушения","Полные результаты",
                      "Контроль устранения","Подтверждение проверки","Просрочено",
                      "Нет данных","QR-код недоступен","Аудитор: личность скрыта"):
            assert label in extracted
        assert "<без HTML>" in extracted
        assert "OPERATIONAL 3.0 / 06 из 06" in extracted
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
        assert text.count("OPERATIONAL 3.0 /")>6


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
