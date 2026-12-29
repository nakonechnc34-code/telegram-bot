"""Fixed synthetic corpus. No accounting adapter, no inferred values or receipt write."""
from datetime import date
from decimal import Decimal, ROUND_HALF_UP, localcontext, Context
from hashlib import sha256
import json
import re

SINGLE = ("93f06adf928cdc60e413b4b74ad56df3183e3e3bcc9a336c7b6db57c39401c55",)
THREE = ("f635b86123145614639eac9bf70e2372f5ac141c4e240200cbaa10e467d65513",
         "7f0648ed00a651c12a704f724710d897ea5461e94a4c1ee78c8796d3aeb06d79",
         "f55c996d50fa64476cd7194204446daa32074065535475851f83cd9d501c9f83")
BLANK = ("39d7602ab64725842022fdcaec1e9f23966c79d3dd4880f8a12d28786fa60e9e",)
FILES = {BLANK:("blank.png",), SINGLE:("single.png",), THREE:("01.png","02.png","03.png")}
MIME = "application/vnd.wokker.synthetic-pages+json"
META = ("index","count","number","date","supplier","warehouse","subtotal","carry","running","total")
ROW = ("sku","name","pack","unit","qty","price","amount")
BOUND = "a"  # Separate recipient for this one synthetic restaurant. No wildcard.
MODE = "synthetic-091"


def check(ok, message="Проверьте состав учебного документа."):
    if not ok:
        raise ValueError(message)


def encode(data):
    return json.dumps(data,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(",",":")).encode()


def manifest(pages):
    check(tuple(pages) in FILES,"Нужен один учебный лист или три разных листа в печатном порядке.")
    return encode({"format":MODE,"pages":list(pages)})


SETS = {sha256(manifest(s)).hexdigest():s for s in FILES}


def identify(images):
    check(1<=len(images)<=3 and all(type(b) is bytes and 0<len(b)<=50000 for b in images))
    return sha256(manifest([sha256(b).hexdigest() for b in images])).hexdigest()


def number(text,qty=False):
    check(type(text) is str and re.fullmatch(r"[0-9]{1,10}(?:[.,][0-9]{1,"+
          ("3" if qty else "2")+r"})?",text),"Проверьте количество, цену и сумму.")
    x=Decimal(text.replace(",","."))
    check(not qty or x>0,"Количество должно быть положительным.")
    return x


def field(text):
    check(type(text) is str and text.isprintable() and 1<=len(text)<=150 and text==text.strip()
          and ";" not in text and "|" not in text and not re.search(r"[?�…]|\.\.\.",text)
          and text.casefold() not in ("нет","не знаю","н/д","unknown","-","нет данных")
          and re.search("[0-9A-Za-zА-Яа-яЁё]",text),"Перепишите читаемое поле с оригинала.")
    return text


def validate(pages, digests):
    """Manual transcription, not an OCR assertion. Decimal arithmetic independent of locale."""
    manifest(digests)
    check(type(pages) is list and len(pages)==len(digests))
    header=None
    items=[]
    running=Decimal(0)
    with localcontext(Context(prec=32)):
        for i,p in enumerate(pages,1):
            check(type(p) is dict and set(p)==set(META)|{"rows"} and all(type(p[k]) is str for k in META))
            check(p["index"]==str(i) and p["count"]==str(len(pages)),"Проверьте номер листа и число листов.")
            day=p["date"]
            if re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}",day):
                day="-".join(reversed(day.split(".")))
            check(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}",day),"Проверьте дату.")
            try:
                date.fromisoformat(day)
            except ValueError:
                raise ValueError("Такой даты нет в календаре.") from None
            check(re.fullmatch(r"[А-Яа-яЁёA-Za-z0-9][А-Яа-яЁёA-Za-z0-9._/-]{0,79}",p["number"]),"Проверьте номер.")
            current=[p["number"],day,field(p["supplier"])]
            if header is None:
                header=current+[field(p["warehouse"])]
            check(header[:3]==current and p["warehouse"] in ("",header[3]),"Реквизиты листов различаются.")
            check(type(p["rows"]) is list and 1<=len(p["rows"])<=50-len(items),"Проверьте число позиций.")
            if p["carry"]:
                check(i>1 and number(p["carry"])==running,"Не сходится перенос.")
            subtotal=Decimal(0)
            for raw in p["rows"]:
                check(type(raw) is list and len(raw)==len(ROW),"На строку нужны семь полей.")
                sku,name,pack,unit,qty,price,amount=map(field,raw)
                check(all(re.fullmatch(r"[А-Яа-яЁёA-Za-z0-9._/-]{1,80}",x) for x in (sku,unit)))
                check(not any(item["sku"]==sku for item in items),"Повтор артикула.")
                q,c,a=number(qty,True),number(price),number(amount)
                check((q*c).quantize(Decimal("0.01"),rounding=ROUND_HALF_UP)==a,
                      "Количество × цена расходится с суммой строки.")
                items.append(dict(zip(ROW,[sku,name,pack,unit,format(q.normalize(),"f"),f"{c:.2f}",f"{a:.2f}"])))
                subtotal+=a
            running+=subtotal
            check(not p["subtotal"] or number(p["subtotal"])==subtotal,"Не сходится итог листа.")
            check(not p["running"] or number(p["running"])==running,"Не сходится итог с начала.")
            check((i<len(pages) and not p["total"]) or
                  (i==len(pages) and p["total"] and number(p["total"])==running),"Проверьте итог накладной.")
    return dict(zip(("number","date","supplier","warehouse"),header),
                items=items,total=f"{running:.2f}",pages=len(pages))


def compare_order(result,witness):
    if witness is None:
        return "unlinked"
    match=[(r["sku"],r["name"],r["unit"],number(r["qty"],True)) for r in result["items"]]
    try:
        frozen=[(r["sku"],r["name"],r["unit"],number(r["quantity_token"],True)) for r in witness["items"]]
        return "items_equal" if sorted(match)==sorted(frozen) else "different"
    except (ValueError,TypeError,KeyError):
        return "unknown"


def compare_sandbox(result, reference):
    """Only operator-supplied synthetic input. No implied lookup or remote write."""
    if reference is None:
        return "нет учебной выгрузки"
    check(type(reference) is dict and set(reference)==set(result))
    return "совпало" if encode(result)==encode(reference) else "расхождение"


def strict_json(raw):
    def pairs(fields):
        obj={}
        for name,value in fields:
            check(name not in obj,"Неоднозначный ответ учебного сервера.")
            obj[name]=value
        return obj

    def reject(_):
        raise ValueError("Недопустимый формат JSON.")

    return json.loads(raw,object_pairs_hook=pairs,parse_constant=reject)


def sandbox_checks(result, refs, sha):
    """Report only the differing field names, never the contents of external copies."""
    report={}
    for source in ("DocsInBox","iiko"):
        data=refs.get(source) if type(refs) is dict else None
        ref=data.get(sha) if type(data) is dict else None
        if (type(ref) is not dict or set(ref)!=set(result) or type(ref["items"]) is not list
                or not ref["items"] or len(ref["items"])>50 or any(
                    type(r) is not dict or set(r)!=set(ROW) or
                    not all(type(v) is str and v for v in r.values()) for r in ref["items"])
                or any(type(ref[k]) is not type(result[k]) or not ref[k] for k in result)):
            report[source]={"state":"missing","fields":[]}
            continue
        differences=[k for k in result if k!="items" and ref[k]!=result[k]]
        if len(result["items"])!=len(ref["items"]):
            differences.append("items")
        else:
            differences.extend(key for key in ROW if any(
                a[key]!=b[key] for a,b in zip(result["items"],ref["items"],strict=True)))
        report[source]={"state":"different" if differences else "equal","fields":differences}
    return report


def order_checks(result,witness,supplier):
    """A delivery day is a comparison hint, never a document date to infer."""
    comparison=compare_order(result,witness)
    issues=[]
    if not supplier or result["supplier"]!=supplier:
        issues.append("supplier")
    if witness is not None and witness.get("date")!=result["date"]:
        issues.append("date")
    if comparison=="different":
        ordered={r["sku"]:r for r in witness["items"]}
        actual={r["sku"]:r for r in result["items"]}
        if ordered.keys()!=actual.keys():
            issues.append("sku")
        for key in ("name","unit","qty"):
            for sku in actual.keys() & ordered.keys():
                a,b=actual[sku],ordered[sku]
                same=(number(a[key],True)==number(b["quantity_token"],True)
                      if key=="qty" else a[key]==b[key])
                if not same:
                    issues.append(key)
                    break
    return {"comparison":comparison,"order_issues":issues}
