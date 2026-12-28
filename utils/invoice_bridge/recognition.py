"""Call only the 0.9.0 bundled, hash-checked WinRT reader. Return suggestions, never marks."""
from hashlib import sha256
from types import SimpleNamespace
from .contract import META, SETS, identify, validate


def recognize(images):
    from win_local import run, dimensions, validate_passes
    digests=SETS[identify(images)]
    replies=[]
    for raw in images:
        size=dimensions(raw,".png")
        replies.append(validate_passes(run("Recognize",raw,size),size))
    return assess(images,replies,digests)


def assess(images,replies,digests):
    from invoice_pages import Blocked, _read, _check
    photos=[SimpleNamespace(digest=sha256(data).hexdigest(),passes=tuple(tuple(columns(lines)) for lines in passes))
            for data,passes in zip(images,replies,strict=True)]
    if tuple(x.digest for x in photos)!=digests or digests!=SETS[identify(images)]:
        raise ValueError("Другие снимки")
    try:
        sheets=[_read(photo,i)[0][0] for i,photo in enumerate(photos,1)]
        _check(sheets,digests)
        pages=[dict({k:str(getattr(s,k) or "") for k in META},rows=[list(r) for r in s.rows]) for s in sheets]
        validate(pages,digests)
    except (Blocked,ValueError):
        pages=None
    return replies,pages


def columns(lines):
    """Retain every line. Only a printed seven-column heading permits wide gaps as separators."""
    import re
    heading="артикул наименование фасовка единица количество цена сумма".split()
    table=False
    for line in lines:
        if not table and line.lower().split()==heading:
            table=True
            yield ";".join(heading)
        elif table and ";" not in line and "|" not in line:
            cells=re.split(r"(?:[ ]{2,}|\t+)",line.strip())
            if line.lower().strip().startswith(("итого","всего","перенос")):
                table=False
            yield ";".join(cells) if table and len(cells)==7 else line
        else:
            yield line


def hints(passes):
    """Read-only fragments for a failed strict parse. No voting on digits or lookalikes."""
    from datetime import date
    import re
    from .contract import field,number
    if len(passes)!=4:
        return {}
    samples=[]
    for lines in passes:
        seen={}
        for raw in lines:
            text=raw.strip()
            if match:=re.fullmatch(r"(?:Товарная )?Накладная №\s*([А-Яа-яЁёA-Za-z0-9._/-]{1,80}) от ([0-9.\-]+)",text,re.I):
                seen.setdefault("number",[]).append(match[1])
                seen.setdefault("date",[]).append(match[2])
            elif match:=re.fullmatch(r"(Поставщик|Склад|Итого|Итого по накладной):\s*(.+)",text,re.I):
                key={"поставщик":"supplier","склад":"warehouse"}.get(match[1].lower(),"total")
                seen.setdefault(key,[]).append(match[2])
        samples.append(seen)
    result={}
    for key,values in samples[0].items():
        if len(values)!=1 or not all(p.get(key)==values for p in samples):
            continue
        try:
            val=field(values[0])
            if key=="total":
                number(val)
            if key=="date":
                if not re.fullmatch(r"(?:[0-9]{2}\.[0-9]{2}\.[0-9]{4}|[0-9]{4}-[0-9]{2}-[0-9]{2})",val):
                    continue
                date.fromisoformat("-".join(reversed(val.split("."))) if "." in val else val)
            result[key]=val
        except ValueError:
            continue
    return result
