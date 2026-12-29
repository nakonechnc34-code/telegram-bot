"""Independent synthetic transcriptions, never sent to recognition or used to prefill."""
from pathlib import Path
from utils.invoice_bridge.contract import FILES, META, SINGLE, THREE, SETS, identify

DIR=Path(__file__).parent/"fixtures"/"invoice-pages"
SAMPLES={sha:tuple((DIR/name).read_bytes() for name in FILES[seq]) for sha,seq in SETS.items()}
if any(identify(raw)!=sha for sha,raw in SAMPLES.items()):
    raise ValueError("Synthetic corpus changed")


def transcript(key):
    if key==SINGLE:
        data=[(["1","1","Т-902","27.12.2026","Учебный поставщик","Тест А","100,00","","","100,00"],
               [["A","Рис учебный","весовой","кг","2,500","40,00","100,00"]])]
    elif key==THREE:
        data=[
            (["1","3","УЧ-00081","10.12.2026","ООО Учебная мельница","Учебный 1","73,60","","",""],
             [["Я-009","Мука пшеничная","мешок 5 кг","кг","2,5","12,34","30,85"],
              ["А-001","Соль","пачка 1 кг","шт","3","14,25","42,75"]]),
            (["2","3","УЧ-00081","2026-12-10","ООО Учебная мельница","","13,55","73,60","87,15",""],
             [["0007","Сахар","мешок 1 кг","кг","1,125","12,04","13,55"]]),
            (["3","3","УЧ-00081","10.12.2026","ООО Учебная мельница","Учебный 1","105,04","87,15","","192,19"],
             [["Б-040","Молоко","пакет 1 л","шт","4","25,01","100,04"],
              ["А-010","Дрожжи","пачка 10 г","шт","1","5","5"]])]
    else:
        raise ValueError
    return [dict(zip(META,header),rows=rows) for header,rows in data]
