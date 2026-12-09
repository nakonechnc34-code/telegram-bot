"""Validated supplier matrix definitions. No source formulas or historical quantities."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
import re
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

QTY = re.compile(r"([0-9]{1,6}(?:[.,][0-9]{1,3})?)(?:\s*([а-яё.]{1,10}))?", re.IGNORECASE)
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
UNITS = {"к":"к","кор":"к","кор.":"к","коробка":"к","каробка":"к",
         "п":"п","пач":"п","пач.":"п","пачка":"п",
         "б":"б","шт":"шт","шт.":"шт","уп":"уп","уп.":"уп","упак":"уп","упак.":"уп"}
UNIT_TYPES = ("к","п","б","шт","уп")
META = {"name","address","legal","window","phone","phone2"}


def clean(value, maxlen, *, empty=False):
    if not isinstance(value,str):
        raise ValueError()
    v = value.strip()
    if (not v and not empty) or len(v)>maxlen or (v and not v.isprintable()):
        raise ValueError()
    return v


def normalized(value):
    v = unicodedata.normalize("NFKC", value).casefold().replace("ё","е")
    return " ".join(re.sub(r"[^\w]+"," ",v).split())


def parse_package(body):
    if not isinstance(body,dict) or body.get("version")!=1:
        raise ValueError()
    entries=body.get("suppliers")
    if not isinstance(entries,list) or not 1<=len(entries)<=12:
        raise ValueError()
    result=[]
    names=set()
    for entry in entries:
        name=clean(entry["name"],120)
        key=normalized(name)
        if not key or key in names:
            raise ValueError()
        names.add(key)
        headers=entry["headers"]
        if not isinstance(headers,list) or not 3<=len(headers)<=9:
            raise ValueError()
        headers=[clean(h,100) for h in headers]
        unit_column=entry["unit_column"]
        if type(unit_column) is not int or not 3<=unit_column<=len(headers):
            raise ValueError()
        header_row=entry["header_row"]
        if type(header_row) is not int or not 6<=header_row<=16:
            raise ValueError()
        fields=entry["site_fields"]
        if not isinstance(fields,dict) or not 1<=len(fields)<=8 or "name" not in fields:
            raise ValueError()
        if not set(fields)<=META or len(set(fields.values()))!=len(fields):
            raise ValueError()
        if any(type(r) is not int or not 3<=r<=header_row for r in fields.values()) or fields["name"]==header_row:
            raise ValueError()
        suffixes=entry["suffixes"]
        if not isinstance(suffixes,list) or len(suffixes)>len(UNIT_TYPES) or not set(suffixes)<=set(UNIT_TYPES):
            raise ValueError()
        sites=entry["sites"]
        if not isinstance(sites,list) or not 1<=len(sites)<=60:
            raise ValueError()
        site_defs, alias_seen=[],set()
        for source in sites:
            site={k:clean(source.get(k,""),200,empty=k!="name") for k in fields}
            aliases=source.get("aliases",[])
            if not isinstance(aliases,list) or len(aliases)>8:
                raise ValueError()
            aliases=list(dict.fromkeys(normalized(clean(a,160)) for a in [site["name"],*aliases]))
            if "" in aliases or alias_seen.intersection(aliases):
                raise ValueError()
            alias_seen.update(aliases)
            site["aliases"]=aliases
            site_defs.append(site)
        rows=entry["items"]
        if not isinstance(rows,list) or not 1<=len(rows)<=500:
            raise ValueError()
        items,keys,seen_rows=[],set(),set()
        for r in rows:
            sku=clean(r["sku"],40)
            number=r["row"]
            cells=r["cells"]
            if not SKU.fullmatch(sku) or sku.casefold() in keys or type(number) is not int:
                raise ValueError()
            if not header_row < number <= 800 or number in seen_rows:
                raise ValueError()
            if not isinstance(cells,list) or len(cells)!=len(headers) or type(r["hidden"]) is not bool:
                raise ValueError()
            keys.add(sku.casefold())
            seen_rows.add(number)
            items.append({"sku":sku,"name":clean(r["name"],160),"unit":clean(r["unit"],32,empty=True),
                          "article":clean(r["article"],40,empty=True),"hidden":r["hidden"],
                          "row":number,"cells":[clean(c,240,empty=True) for c in cells],
                          "suffixes":list(dict.fromkeys(suffixes))})
        layout={"headers":headers,"header_row":header_row,"fields":fields,"sites":site_defs,
                "sheet":clean(entry["sheet"],31),"unit_column":unit_column}
        if re.search(r'[\[\]\\/:?*]',layout["sheet"]):
            raise ValueError()
        result.append((name,sorted(items,key=lambda r:r["row"]),layout))
    return sorted(result,key=lambda r:r[0])


def split_count(value):
    m=QTY.fullmatch(value.strip()) if isinstance(value,str) else None
    if not m:
        raise ValueError()
    suffix=UNITS.get(m[2].casefold()) if m[2] else ""
    if suffix is None:
        raise ValueError()
    return Decimal(m[1].replace(",",".")),suffix


def format_count(amount,suffix):
    return format(amount,"f")+(f" {suffix}" if suffix else "")


def subtotal(orders):
    result=defaultdict(lambda:defaultdict(Decimal))
    for order in orders:
        for sku,value in order["quantities"].items():
            amount,suffix=split_count(value)
            result[sku][suffix]+=amount
    return {sku:" + ".join(format_count(amount,suffix) for suffix,amount in sorted(groups.items()))
            for sku,groups in result.items()}


def _write(ws,row,col,value):
    c=ws.cell(row,col,value or None)
    if isinstance(value,str) and value:
        c.data_type="s"
    return c


def placements(orders, layout):
    pinned={site["restaurant_key"]:(i,site) for i,site in enumerate(layout["sites"]) if site.get("restaurant_key")}
    idx={alias:(i,site) for i,site in enumerate(layout["sites"]) if not site.get("restaurant_key")
         for alias in site["aliases"]}
    prepared=[]
    for order in orders:
        if order["quantities"]:
            placement,site=pinned.get(order["key"],idx.get(normalized(order["name"]),(len(layout["sites"]),{})))
            prepared.append((placement,order,site))
    matches=defaultdict(int)
    for position,_,_ in prepared:
        matches[position]+=1
    return [(position,order,site if matches[position]==1 else {}) for position,order,site
            in sorted(prepared,key=lambda t:(t[0],t[1]["name"],t[1]["key"]))]


def matrix(name, day, catalog, orders, layout, order_day=None, routing=None):
    """Use supplier's column positions; never copy amounts, formulas or foreign orders."""
    wb=Workbook()
    ws=wb.active
    ws.title=layout["sheet"]
    head=layout["header_row"]
    fields=layout["fields"]
    first=len(layout["headers"])+1
    if first <= 5:
        _write(ws,1,1,"ЗАКАЗ")
        date_row,date_col,delivery_row,delivery_col=1,2,1,4
        _write(ws,1,3,"ПОСТАВКА")
    else:
        _write(ws,2,2,"ВОККЕР")
        _write(ws,2,4,"ЗАКАЗ")
        _write(ws,3,4,"ПОСТАВКА")
        date_row,date_col,delivery_row,delivery_col=2,5,3,5
    if order_day:
        ws.cell(date_row,date_col,date.fromisoformat(order_day)).number_format="dd.mm.yyyy"
    ws.cell(delivery_row,delivery_col,date.fromisoformat(day)).number_format="dd.mm.yyyy"
    for j,value in enumerate(layout["headers"],1):
        _write(ws,head,j,value)

    prepared=placements(orders,layout)
    for col,(_,order,_) in enumerate(prepared,first):
        info=(routing or {}).get(order["key"],{})
        for f,r in sorted(fields.items()):
            val=(info.get("name") or order["name"]) if f=="name" else info.get(f,"")
            _write(ws,r,col,val)
        ws.column_dimensions[get_column_letter(col)].width=22

    for j in range(1,first):
        ws.column_dimensions[get_column_letter(j)].width=58 if j==2 else 17
    for item in catalog:
        r=item["row"]
        ws.row_dimensions[r].hidden=bool(item.get("hidden"))
        ws.row_dimensions[r].height=30 if len(item["name"])>55 else 17
        for j,value in enumerate(item["cells"],1):
            _write(ws,r,j,value)
        ws.cell(r,2).alignment=Alignment(wrap_text=True,vertical="center")
        for col,(_,order,_) in enumerate(prepared,first):
            value=order["quantities"].get(item["sku"])
            if value:
                amount,suffix=split_count(value)
                if suffix:
                    _write(ws,r,col,format(amount,"f").replace(".",",")+suffix)
                else:
                    ws.cell(r,col,amount).number_format="0.###"
    for r in {head,fields["name"]}:
        for j in range(1,first+len(prepared)):
            cell=ws.cell(r,j)
            cell.fill=PatternFill("solid",fgColor="F2E6E9")
            cell.font=Font(name="Arial",bold=True,color="70192B")
            cell.alignment=Alignment(wrap_text=True,vertical="center")
        ws.row_dimensions[r].height=32
    ws.freeze_panes=f"{get_column_letter(first)}{head+1}"
    contacts=wb.create_sheet("Данные ресторанов" if ws.title.casefold()!="данные ресторанов" else "Реквизиты ресторанов")
    for j,key in enumerate(("Ресторан","Адрес","Организация","Приёмка","Телефон"),1):
        cell=_write(contacts,1,j,key)
        cell.font=Font(name="Arial",bold=True,color="70192B")
        cell.fill=PatternFill("solid",fgColor="F2E6E9")
        contacts.column_dimensions[get_column_letter(j)].width=(28,48,30,20,25)[j-1]
    for row,(_,order,_) in enumerate(prepared,2):
        info=(routing or {}).get(order["key"],{})
        for j,value in enumerate((info.get("name") or order["name"],info.get("address"),
                                   info.get("legal"),info.get("window"),info.get("phone")),1):
            _write(contacts,row,j,value)
    contacts.freeze_panes="A2"
    output=BytesIO()
    wb.save(output)
    return output.getvalue()
