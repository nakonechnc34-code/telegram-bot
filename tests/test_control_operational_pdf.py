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
        assert text.count("комментарий для") + text.count("комментарий\nдля") <= 180
        assert text.count("переноса.") == 180
        assert "Подтверждение проверки" in text
        assert text.count("OPERATIONAL 3.0 /")>6
