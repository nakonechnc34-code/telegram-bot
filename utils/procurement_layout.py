"""Validated supplier matrix definitions. No source formulas or historical quantities."""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from io import BytesIO
import re
import textwrap
import unicodedata

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

QTY = re.compile(r"([0-9]{1,6}(?:[.,][0-9]{1,3})?)(?:\s*([а-яё.]{1,10}))?", re.IGNORECASE)
SKU = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,39}")
UNITS = {"к":"к","кор":"к","кор.":"к","коробка":"к","каробка":"к",
         "п":"п","пач":"п","пач.":"п","пачка":"п",
         "б":"б","шт":"шт","шт.":"шт","уп":"уп","уп.":"уп","упак":"уп","упак.":"уп"}
UNIT_TYPES = ("к","п","б","шт","уп")
MAX_PRODUCT_ROW = 800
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


def price_column(layout):
    """Edit a price only when the supplier template has one clear price column."""
    columns = [i for i, header in enumerate((layout or {}).get("headers", ()))
               if i >= 2 and i + 1 != (layout or {}).get("unit_column") and normalized(header) in {"цена", "прайс", "цена за единицу", "цена за шт", "цена за штуку", "цена за коробку"}]
    return columns[0] if len(columns) == 1 else None


def price_text(value):
    """Accept an optional fixed-point ruble price, never a float or formula."""
    raw = clean(value, 16, empty=True)
    if not raw:
        return ""
    if not re.fullmatch(r"[0-9]{1,9}(?:[.,][0-9]{1,2})?", raw):
        raise ValueError()
    return format(Decimal(raw.replace(",", ".")), ".2f")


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
            if not header_row < number <= MAX_PRODUCT_ROW or number in seen_rows:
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


def matrix(name, day, catalog, orders, layout, order_day=None, routing=None, *, header_contacts=False):
    """Use supplier's column positions; never copy amounts, formulas or foreign orders."""
    wb=Workbook()
    ws=wb.active
    ws.title=layout["sheet"]
    prepared=placements(orders,layout)
    original_head=layout["header_row"]
    include_contacts=bool(header_contacts and prepared)
    contact_names=(("address","Адрес"),("window","Время приёмки"),("phone","Телефон"))
    if include_contacts:
        # Keep only delivery essentials in the visible header. Product row offsets
        # stay the same relative to the quantity header in the supplier template.
        fields={"name":3, **{field:row for row,(field,_) in enumerate(contact_names,4)}}
        head=7
    else:
        fields=layout["fields"]
        head=original_head
    def rendered_row(row):
        return row+head-original_head
    # Keep supplier column order, but omit the retired remarks column at render time
    # so both old and newly imported layouts use the same presentation.
    def external_column(header):
        name=normalized(header)
        return not name.startswith("примечан") and not (
            name.startswith(("сумма","стоимость","итого в руб","итого руб","всего в руб","всего руб"))
            or name in {"итого","итого ₽"})
    source_cols=[i for i,h in enumerate(layout["headers"]) if external_column(h)]
    first=len(source_cols)+1
    last=first+len(prepared)-1
    routing=routing or {}
    ws.sheet_view.showGridLines=False
    ws.sheet_view.zoomScale=95
    ws.sheet_properties.pageSetUpPr.fitToPage=True
    ws.page_setup.orientation="landscape"
    ws.page_setup.fitToWidth=1
    ws.page_setup.fitToHeight=0
    ws.page_margins.left=ws.page_margins.right=0.28
    ws.page_margins.top=ws.page_margins.bottom=0.36
    ws.print_title_rows=f"1:{head}"
    ink="241E23"
    red="8B263C"
    pale="F8EEF1"
    faint="F9F8FA"
    edge=Side(style="thin",color="E8E2E6")
    dark=PatternFill("solid",fgColor=red)
    shade=PatternFill("solid",fgColor=pale)
    white=PatternFill("solid",fgColor="FFFFFF")
    zebra=PatternFill("solid",fgColor=faint)
    header_text={"единица измерения":"Ед. изм.","единица":"Ед. изм.",
                 "мин кратность заказа":"Мин. кратность","цена за штуку":"Цена за шт."}
    ws.merge_cells(start_row=1,start_column=1,end_row=1,end_column=last)
    title=_write(ws,1,1,f"WOKKER  /  Заказ поставщику «{name}»")
    title.font=Font(name="Arial",size=15,bold=True,color="FFFFFF")
    title.fill=dark
    title.alignment=Alignment(vertical="center",indent=1)
    ws.row_dimensions[1].height=30
    ws.merge_cells(start_row=2,start_column=1,end_row=2,end_column=last)
    delivery=date.fromisoformat(day).strftime("%d.%m.%Y")
    ordered=date.fromisoformat(order_day).strftime("%d.%m.%Y") if order_day else None
    dates=_write(ws,2,1,(f"Заказ: {ordered}     " if ordered else "")+f"Поставка: {delivery}")
    dates.font=Font(name="Arial",size=10,color=red,bold=True)
    dates.fill=shade
    dates.alignment=Alignment(vertical="center",indent=1)
    ws.row_dimensions[2].height=22
    for j,i in enumerate(source_cols,1):
        value=layout["headers"][i]
        _write(ws,head,j,header_text.get(normalized(value),value[:1].upper()+value[1:].lower()))
        width=11 if i==0 else 56 if i==1 else 12 if "кратность" in normalized(value) else 10
        ws.column_dimensions[get_column_letter(j)].width=width
    metadata_rows=set()
    meta_labels={"address":"Адрес","legal":"Организация","window":"Приёмка",
                 "phone":"Телефон","phone2":"Доп. телефон"}
    if include_contacts:
        meta_labels.update(contact_names)
    contact_keys={field for field,_ in contact_names} if include_contacts else set()
    for col,(_,order,_) in enumerate(prepared,first):
        info=routing.get(order["key"],{})
        ws.column_dimensions[get_column_letter(col)].width=25 if include_contacts else 17
        for f,r in sorted(fields.items()):
            # A supplier's legacy telephone/address may have occupied the
            # quantity-header row. Keep that information on the contacts sheet.
            if r==head:
                continue
            val=(info.get("name") or order["name"]) if f=="name" else info.get(f,"")
            if f in contact_keys:
                val=val or "—"
            cell=_write(ws,r,col,val)
            cell.alignment=Alignment(wrap_text=True,vertical="center",horizontal="center")
            if val:
                metadata_rows.add(r)
                if f in meta_labels:
                    label=_write(ws,r,2,meta_labels[f])
                    label.font=Font(name="Arial",size=9,color="62565D")
                    label.alignment=Alignment(vertical="center")
                if f!="name":
                    cell.font=Font(name="Arial",size=9,color="62565D")
                    if f in contact_keys:
                        lines=sum(max(1,len(textwrap.wrap(part,width=24))) for part in str(val).splitlines()) or 1
                        height=min(408,max(19,lines*13+6))
                    else:
                        height=28 if len(val)>23 else 17
                    ws.row_dimensions[r].height=max(ws.row_dimensions[r].height or 0,height)
        _write(ws,head,col,"Кол-во")
    for r in range(3,head):
        if r not in metadata_rows:
            ws.row_dimensions[r].hidden=True
    for item in catalog:
        r=rendered_row(item["row"])
        ws.row_dimensions[r].hidden=bool(item.get("hidden"))
        ws.row_dimensions[r].height=31 if len(item["name"])>55 else 18
        fill=white if r%2==0 else zebra
        for j,i in enumerate(source_cols,1):
            value=item["cells"][i]
            # Leading zeroes are part of an alphanumeric or padded article code.
            if i==0 and re.fullmatch(r"[1-9][0-9]{0,11}",value):
                value=int(value)
            c=_write(ws,r,j,value)
            c.font=Font(name="Arial",size=10,color=ink)
            c.alignment=Alignment(wrap_text=True,vertical="center",horizontal="left" if i==1 else "center")
            c.fill=fill
            if i==1 and len(value)>110:
                ws.row_dimensions[r].height=44
        for col,(_,order,_) in enumerate(prepared,first):
            value=order["quantities"].get(item["sku"])
            c=ws.cell(r,col)
            c.fill=fill
            c.border=Border(left=edge)
            c.alignment=Alignment(vertical="center",horizontal="center")
            if value:
                amount,suffix=split_count(value)
                if suffix:
                    _write(ws,r,col,format(amount,"f").replace(".",",")+suffix)
                else:
                    c.value=amount
                    c.number_format="General"
                c.fill=shade
                c.font=Font(name="Arial",size=10,bold=True,color=red)
    for r in {head,fields["name"]}:
        for j in range(1,last+1):
            cell=ws.cell(r,j)
            cell.fill=shade if r!=head else dark
            cell.font=Font(name="Arial",size=10,bold=True,color=red if r!=head else "FFFFFF")
            cell.alignment=Alignment(wrap_text=True,vertical="center",horizontal="center" if j==1 or j>=first else "left",indent=1 if 1<j<first else 0)
        if r==fields["name"] and prepared:
            label=_write(ws,r,2,"Рестораны")
            label.font=Font(name="Arial",size=10,bold=True,color=red)
        ws.row_dimensions[r].height=30
    ws.freeze_panes=f"{get_column_letter(first)}{head+1}"
    ws.print_area=f"A1:{get_column_letter(last)}{rendered_row(max(item['row'] for item in catalog))}"
    if not include_contacts:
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
        contacts.sheet_view.showGridLines=False
        contacts.freeze_panes="A2"
    output=BytesIO()
    wb.save(output)
    return output.getvalue()
