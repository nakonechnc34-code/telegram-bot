"""Operational 3.0 PDF layout, based on approved A4 reference.
Input is the authorized report projection. This module has no network or DB access.
Photos and secure QR will be connected in their own implementation stages.
"""
from io import BytesIO
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from threading import Lock
from xml.sax.saxutils import escape

from PIL import Image, ImageOps
from reportlab.lib.utils import ImageReader
from reportlab.lib.colors import HexColor
from reportlab.graphics.barcode.qr import QrCodeWidget
from reportlab.graphics.shapes import Drawing
from reportlab.graphics import renderPDF
from routes.control_operational import report_url
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Paragraph

W,H=595.28,841.89
M=40
CW=W-2*M
RED,DARK,GREEN,AMBER,MUTED,LINE,LIGHT,WHITE=(
    "#D5132B","#172330","#16804C","#A56408","#627184","#DFE5EB","#F2F5F7","#FFFFFF")
STATUS={"passed":("Соответствует",GREEN),"failed":("Нарушение",RED),
        "excluded":("Не применимо",MUTED),"evidence":("Подтверждение",MUTED),
        "unanswered":("Без ответа",MUTED),"unknown":("Нет оценки",MUTED)}
TASK_STATUS={"new":"Новая","in_progress":"В работе","review":"На проверке","closed":"Закрыта"}
FONT_LOCK=Lock()
FONT_DIR=Path(__file__).resolve().parents[1]/"assets"/"report-fonts"


def register_fonts():
    with FONT_LOCK:
        for name,style in (("OpR","Regular"),("OpB","Bold"),("OpS","Medium")):
            if name in pdfmetrics.getRegisteredFontNames():
                continue
            path=FONT_DIR/("NotoSans-"+style+".ttf")
            pdfmetrics.registerFont(TTFont(name,str(path)))


def number(value,suffix="%"):
    if value is None:
        return "—"
    return f"{value:g}".replace(".",",")+suffix


def date(value,short=False):
    if not value:
        return "Не указан"
    return datetime.fromisoformat(value).astimezone(ZoneInfo("Europe/Moscow")).strftime(
        "%d.%m" if short else "%d.%m.%Y, %H:%M")


def prepare_evidence(evidence):
    """Re-encode bounded raster images, without original metadata or attachments."""
    result={}
    for key, raw in (evidence or {}).items():
        try:
            if len(raw)>5*1024*1024:
                continue
            with Image.open(BytesIO(raw)) as im:
                if im.format not in ("JPEG","PNG") or im.width*im.height>20_000_000 or getattr(im,"n_frames",1)!=1:
                    continue
                im=ImageOps.exif_transpose(im)
                im.thumbnail((1200,1200))
                # Composite transparency on white. Do not retain EXIF or other source metadata.
                if "A" in im.getbands() or "transparency" in im.info:
                    rgba=im.convert("RGBA")
                    rgb=Image.new("RGB",rgba.size,"white")
                    rgb.paste(rgba,mask=rgba.getchannel("A"))
                else:
                    rgb=im.convert("RGB")
                out=BytesIO()
                rgb.save(out,format="JPEG",quality=82,optimize=True)
                result[key]=ImageReader(BytesIO(out.getvalue()))
        except (OSError,ValueError,TypeError,SyntaxError,Image.DecompressionBombError):
            continue
    return result


def key_label(key):
    try:
        return ".".join(str(int(v)+1) for v in key.split(":"))
    except (ValueError,AttributeError):
        return str(key)


class Layout:
    def __init__(self,c,report,total,evidence):
        self.c,self.r,self.total=c,report,total
        self.evidence=evidence
        self.n=0
        self.y=153
        self.chapter=0
        self.heading=""
        self.subtitle=""

    def rect(self,x,y,w,h,fill,stroke=None,r=8):
        self.c.setFillColor(HexColor(fill))
        self.c.setStrokeColor(HexColor(stroke or fill))
        self.c.setLineWidth(.7)
        self.c.roundRect(x,H-y-h,w,h,r,fill=1,stroke=int(bool(stroke)))

    def line(self,x,y,x2,y2,col=LINE,width=.7):
        self.c.setStrokeColor(HexColor(col));self.c.setLineWidth(width)
        self.c.line(x,H-y,x2,H-y2)

    def text(self,x,y,s,size=10,font="OpR",color=DARK,align="left"):
        self.c.setFillColor(HexColor(color));self.c.setFont(font,size)
        getattr(self.c,{"left":"drawString","right":"drawRightString","center":"drawCentredString"}[align])(
            x,H-y-size*.84,str(s))

    def paragraph(self,s,w,size=10,font="OpR",color=DARK):
        return Paragraph(escape(str(s)).replace("\n","<br/>"),ParagraphStyle(
            "op",fontName=font,fontSize=size,leading=size*1.35,textColor=HexColor(color),
            splitLongWords=True,spaceBefore=0,spaceAfter=0))

    def para(self,x,y,s,w,size=10,font="OpR",color=DARK):
        p=self.paragraph(s,w,size,font,color);_,h=p.wrap(w,H)
        p.drawOn(self.c,x,H-y-h)
        return h

    def photo(self,x,y,w,h,kind,pid):
        image=self.evidence.get((kind,str(pid))) if pid else None
        if image is None:
            self.rect(x,y,w,h,LIGHT,LINE,r=5)
            self.para(x+8,y+h/2-8,"Материалы на согласовании" if self.r.get("privacy_pending") else "Фото недоступно" if pid else "Фото не предоставлено",w-16,9,color=MUTED)
            return
        iw,ih=image.getSize()
        scale=min(w/iw,h/ih)
        dw,dh=iw*scale,ih*scale
        self.c.drawImage(image,x+(w-dw)/2,H-y-(h+dh)/2,dw,dh)

    def extra_before_photos(self, v):
        ids = v.get("before_photo_ids") or []
        for start in range(1, len(ids), 3):
            self.ensure(110)
            self.text(M,self.y,"Дополнительные фотографии · "+key_label(v["key"]),9,"OpS",MUTED)
            for i,pid in enumerate(ids[start:start+3]):
                self.photo(M+i*170,self.y+15,160,85,"before",pid)
            self.y+=110

    def repeat_label(self,v):
        repeat=v.get("repeat")
        if repeat and repeat["previous_failed"] is True:
            return "Повтор · "+("не менее " if repeat["lower_bound"] else "")+str(repeat["consecutive"])+" подряд"
        if repeat and repeat["previous_failed"] is False:
            return "Без повтора"
        return "Повторность: нет данных"

    def brand(self):
        self.rect(M,30,27,27,RED,r=6)
        self.text(M+13.5,35,"В",20,"OpB",WHITE,"center")
        self.text(M+36,32,"ВОККЕР",12,"OpB")
        self.text(M+36,46,"CONTROL",9,"OpB",RED)
        self.text(W-M,36,"ОТЧЁТ · WC-"+self.r["id"],8,"OpS",MUTED,"right")
        if self.r.get("report_revision"):
            self.text(W-M,49,"Редакция № "+str(self.r["report_revision"]),8,"OpS",MUTED,"right")
        self.line(M,70,W-M,70)

    def finish(self):
        self.line(M,800,W-M,800)
        self.text(M,811,"WOKKER CONTROL · "+date(self.r["completed_at"],True),8,color=MUTED)
        label=f"OPERATIONAL 3.0 / {self.n:02d}"
        if self.total:
            label+=f" из {self.total:02d}"
        self.text(W-M,811,label,8,"OpS",MUTED,"right")
        self.c.showPage()

    def start(self,chapter,heading,subtitle):
        if self.n:
            self.finish()
        self.n+=1;self.chapter=chapter;self.heading=heading;self.subtitle=subtitle;self.y=153
        self.brand()
        if chapter:
            self.text(M,89,f"{chapter:02d}",12,"OpB",RED)
            self.text(M+35,81,heading,23,"OpB")
            self.text(M+35,113,subtitle,9,color=MUTED)
            self.line(M,137,W-M,137)

    def ensure(self,h):
        if self.y+h>785:
            self.start(self.chapter,self.heading,"Продолжение")

    def flow(self,s,x=M,w=CW,size=10,font="OpR",color=DARK):
        p=self.paragraph(s,w,size,font,color)
        while True:
            room=785-self.y
            _,h=p.wrap(w,H)
            if h<=room:
                p.drawOn(self.c,x,H-self.y-h);self.y+=h+7;return
            pieces=p.split(w,room)
            if pieces:
                first=pieces[0];_,h=first.wrap(w,H)
                first.drawOn(self.c,x,H-self.y-h)
                if len(pieces)!=2:
                    raise ValueError("unexpected paragraph split")
                p=pieces[1]
            self.start(self.chapter,self.heading,"Продолжение")

    def metric(self,x,y,w,label,value,sub=""):
        self.rect(x,y,w,77,LIGHT)
        self.text(x+10,y+11,label,8,"OpS",MUTED)
        self.text(x+10,y+27,value,20,"OpB")
        self.para(x+10,y+55,sub,w-20,8,color=MUTED)

    def cover(self):
        r=self.r
        self.start(0,"Обзор","")
        title_h=self.para(M,89,r["title"],CW,23,"OpB")
        yy=89+title_h+8
        yy+=self.para(M,yy,r["restaurant_name"]+" · "+date(r["completed_at"]),CW,12,color=MUTED)+15
        self.y=yy
        self.ensure(215)
        yy=self.y
        self.rect(M,yy,210,126,DARK,r=10)
        self.text(M+14,yy+13,"ИТОГ",9,"OpS","#BCC9D5")
        self.text(M+14,yy+38,number(r["score"]),43,"OpB",WHITE)
        self.text(M+14,yy+99,"Итоговая оценка",10,"OpB","#F4BF55")
        self.rect(M+222,yy,CW-222,126,LIGHT,r=10)
        self.text(M+235,yy+13,"К ПРЕДЫДУЩЕЙ ПРОВЕРКЕ",8,"OpS",MUTED)
        delta=r["delta_pp"]
        self.text(M+235,yy+37,("+" if delta is not None and delta>0 else "")+number(delta," п.п."),27,"OpB",GREEN if delta is not None and delta>=0 else RED if delta is not None else MUTED)
        history=r["history"]
        previous=(date(history[-2]["completed_at"],True)+": ") if len(history)>=2 else ""
        self.text(M+235,yy+83,previous+number(r["previous_score"])+" / "+date(r["completed_at"],True)+": "+number(r["score"]),10,"OpS")
        self.text(M+235,yy+103,"Одинаковая версия чек-листа",8,color=MUTED)
        y=yy+139;w=(CW-27)/4
        stats=r["summary"]
        network=r.get("network_comparison") or {}
        rank=network.get("rank")
        repeat=(r.get("repeat_analysis") or {}).get("repeat_count")
        count=sum(len(sec["items"]) for sec in r["sections"])
        for i,(l,v,n) in enumerate((
            ("НАРУШЕНИЯ",len(r["violations"]),f"{repeat} повторных" if repeat is not None else f"{r['critical_count']} критических"),
            ("ОЦЕНЕНО",stats["passed"]+stats["failed"],f"{count} в чек-листе"),
            ("ФОТО",r["photo_count"],"из проверки"),("РЕЙТИНГ",f"{rank} из {network['scored_restaurants']}" if rank is not None else "—","Среднее "+number(network.get("average_score")) if rank is not None else "Нет данных"))):
            self.metric(M+i*(w+9),y,w,l,str(v),n)
        self.y=y+89
        p=self.paragraph(r["management_summary"],CW-28,10)
        _,h=p.wrap(CW-28,H)
        if h<=128:
            self.ensure(h+46)
            self.rect(M,self.y,CW,h+38,"#FFF1F2")
            self.text(M+14,self.y+10,"УПРАВЛЕНЧЕСКОЕ РЕЗЮМЕ",10,"OpB",RED)
            self.para(M+14,self.y+27,r["management_summary"],CW-28)
            self.y+=h+49
        else:
            self.flow("УПРАВЛЕНЧЕСКОЕ РЕЗЮМЕ",font="OpB",color=RED)
            self.flow(r["management_summary"])
        self.ensure(60)
        if r.get("privacy_pending"):
            self.flow("Фото и комментарии ожидают проверки конфиденциальности HR. Итоговая оценка сохранена.",size=9,font="OpB",color=AMBER)
        self.flow("Оценка по разделам",size=15,font="OpB")
        for i,sec in enumerate(r["sections"]):
            self.ensure(60)
            score=sec["score"]
            label_h=self.para(M,self.y,sec["title"],CW-80,10,"OpS")
            color=GREEN if score is not None and score>=90 else AMBER if score is not None and score>=70 else RED if score is not None else MUTED
            self.text(W-M,self.y,number(score),13,"OpB",color,"right")
            self.y+=max(18,label_h)+6
            self.rect(M,self.y,CW-58,7,LINE,r=3)
            if score is not None and score>0:
                self.rect(M,self.y,(CW-58)*min(100,score)/100,7,GREEN if score>=90 else AMBER if score>=70 else RED,r=3)
            peers=network.get("sections",[])
            avg=peers[i]["average_score"] if i<len(peers) else None
            if avg is not None:
                xx=M+(CW-58)*min(100,max(0,avg))/100
                self.line(xx,self.y-3,xx,self.y+10,DARK,1)
            self.text(W-M,self.y-2,f"{sec['passed']} из {sec['passed']+sec['failed']}",8,color=MUTED,align="right")
            self.y+=25

    def analytics(self):
        self.start(1,"Динамика и сравнение","История проверок и ориентиры по сети")
        self.text(M,153,"Последние 5 проверок",15,"OpB")
        history=self.r["history"][-5:]
        history=[None]*(5-len(history))+history
        x,y,w,h=M+36,200,CW-55,151
        for v in (0,25,50,75,100):
            yy=y+h*(1-v/100)
            self.line(x,yy,x+w,yy)
            self.text(x-9,yy-5,str(v)+"%",8,color=MUTED,align="right")
        last=None
        for i,entry in enumerate(history):
            xx=x+w*i/4
            self.text(xx,y+h+12,date(entry["completed_at"],True) if entry else "Нет данных",8,color=MUTED,align="center")
            if not entry or entry["score"] is None:
                last=None
                continue
            score=entry["score"];yy=y+h*(1-score/100)
            if last:self.line(*last,xx,yy,RED,2)
            self.c.setFillColor(HexColor(RED));self.c.circle(xx,H-yy,3.8,stroke=0,fill=1)
            self.text(xx,yy-20,number(score),9,"OpB",RED,"center");last=(xx,yy)
        self.y=390
        self.flow("Сопоставление только по одинаковой версии чек-листа. Отсутствующие оценки не заменяются нулём.",size=9,color=MUTED)
        self.y=max(self.y,441)
        network=self.r.get("network_comparison") or {}
        rank=network.get("rank")
        delta=network.get("delta_pp")
        self.flow("Сравнение с ресторанами сети",size=15,font="OpB")
        self.rect(M,self.y,CW,83,LIGHT)
        values=(f"{rank} из {network['scored_restaurants']}" if rank is not None else "—",number(network.get("average_score")),("+" if delta is not None and delta>0 else "")+number(delta," п.п."))
        for i,(label,value) in enumerate(zip(("МЕСТО В РЕЙТИНГЕ","СРЕДНЕЕ ПО СЕТИ","ОТКЛОНЕНИЕ"),values)):
            xx=M+14+i*170
            self.text(xx,self.y+11,label,8,"OpS",MUTED);self.text(xx,self.y+33,value,21,"OpB",GREEN if i==2 and delta is not None and delta>=0 else RED if i==2 and delta is not None else DARK)
        self.y+=99
        if not network:
            self.flow("Данные сравнения недоступны для этого отчёта.",color=MUTED)
        else:
            self.flow("Последняя проверка каждого ресторана за 90 дней на дату аудита. Без оценки в рейтинг не входят.",size=9,color=MUTED)
        self.ensure(30)
        for label,x in (("Раздел",M),("Ресторан",W-M-180),("Сеть",W-M-90),("Разница",W-M)):
            self.text(x,self.y,label,8,"OpS",MUTED,"left" if x==M else "right")
        self.y+=18
        for i,sec in enumerate(self.r["sections"]):
            self.ensure(48)
            self.line(M,self.y,W-M,self.y)
            hh=self.para(M,self.y+8,sec["title"],CW-205,10,"OpS")
            peers=network.get("sections",[])
            avg=peers[i]["average_score"] if i<len(peers) else None
            diff=round(sec["score"]-avg,2) if sec["score"] is not None and avg is not None else None
            self.text(W-M-180,self.y+8,number(sec["score"]),10,"OpB",DARK,"right")
            self.text(W-M-90,self.y+8,number(avg),10,"OpS",MUTED,"right")
            self.text(W-M,self.y+8,("+" if diff is not None and diff>0 else "")+number(diff," п.п."),10,"OpS",GREEN if diff is not None and diff>=0 else RED if diff is not None else MUTED,"right")
            self.y+=max(hh,18)+18

    def violations(self):
        self.start(2,"Нарушения",f"{len(self.r['violations'])} замечаний · критические в приоритете")
        for idx,v in enumerate(self.r["violations"],1):
            label=self.repeat_label(v)
            title=v["text"]
            comment="Комментарий аудитора: "+v["comment"] if v["comment"] else ""
            meta=key_label(v["key"])+" · "+v["section"]+(" · Критическое" if v["critical"] else "")
            tw=CW-184
            th=self.paragraph(title,tw,11,"OpB").wrap(tw,H)[1]
            ch=self.paragraph(comment,tw,10,"OpR",MUTED).wrap(tw,H)[1] if comment else 0
            mh=self.paragraph(meta,tw,8,"OpR",MUTED).wrap(tw,H)[1]
            height=max(170,th+ch+mh+66)
            if height>540:
                # Long comments remain lossless, with normal page breaks.
                self.ensure(80)
                self.flow(f"{idx:02d} · "+label,font="OpB",color=RED)
                self.flow(meta,size=9,color=MUTED)
                self.flow(title,font="OpB",size=11)
                if comment:self.flow(comment,color=MUTED)
                self.ensure(138)
                self.photo(M,self.y,160,130,"before",v["before_photo_id"])
                self.y+=144
                self.extra_before_photos(v)
                continue
            self.ensure(height+12)
            y=self.y
            self.rect(M,y,CW,height,WHITE,LINE)
            self.rect(M,y,4,height,RED,r=2)
            self.text(M+13,y+12,f"{idx:02d}",13,"OpB",RED)
            self.para(M+45,y+12,label,CW-60,10,"OpB",RED if label.startswith("Повтор ·") else MUTED)
            yy=y+36
            yy+=self.para(M+16,yy,meta,tw,8,color=MUTED)+6
            yy+=self.para(M+16,yy,title,tw,11,"OpB")+9
            if comment:self.para(M+16,yy,comment,tw,10,color=MUTED)
            self.photo(W-M-150,y+36,138,height-49,"before",v["before_photo_id"])
            self.y+=height+12
            self.extra_before_photos(v)
        if not self.r["violations"]:self.flow("Нарушений не выявлено.")

    def section_band(self,sec,first_row=45):
        label=sec["title"]
        width=CW-160
        hh=self.paragraph(label,width-20,11,"OpB").wrap(width-20,H)[1]
        height=max(29,hh+14)
        if height>200:
            self.flow(label,size=13,font="OpB")
            self.flow(number(sec["score"]),font="OpB")
            return
        self.ensure(height+min(first_row,500)+4)
        self.rect(M,self.y,CW,height,LIGHT,r=4)
        self.para(M+9,self.y+7,label,width-20,11,"OpB")
        v=sec["score"]
        color=GREEN if v is not None and v>=90 else AMBER if v is not None and v>=70 else RED if v is not None else MUTED
        self.text(W-M-9,self.y+8,f"{sec['passed']} из {sec['passed']+sec['failed']} · "+number(v),10,"OpB",color,"right")
        self.y+=height+4

    def detail_row(self,item):
        title=key_label(item["key"])+" · "+item["text"]
        response="Ответ: "+str(item["value"]) if item["type"] not in ("yes_no_na","photo") and item["value"] is not None else ""
        comment=item["comment"] or ""
        tw=CW-134
        blocks=[(title,9.5,"OpS",DARK),(response,8.5,"OpR",MUTED),(comment,8.5,"OpR",MUTED)]
        text_h=sum(self.paragraph(value,tw,sz,font,color).wrap(tw,H)[1]+2 for value,sz,font,color in blocks if value)
        ids=item.get("photo_ids", [item["photo_id"]] if item["photo_id"] else [])
        h=max(25,text_h+8)+50*((len(ids)+4)//5)
        return title,response,comment,tw,blocks,h

    def details(self):
        self.start(3,"Полные результаты","Все пункты чек-листа")
        for sec in self.r["sections"]:
            first=self.detail_row(sec["items"][0])[-1] if sec["items"] else 0
            self.section_band(sec,first if first<=500 else 62)
            for item in sec["items"]:
                label,col=STATUS.get(item["status"],STATUS["unknown"])
                title,response,comment,tw,blocks,h=self.detail_row(item)
                if h>500:
                    # Preserve long text through the existing paragraph paginator.
                    self.ensure(62)
                    self.flow(title,font="OpS")
                    self.flow(label,size=9,font="OpB",color=col)
                    if response:self.flow(response,size=9)
                    if comment:self.flow(comment,size=9,color=MUTED)
                    ids=item.get("photo_ids", [item["photo_id"]] if item["photo_id"] else [])
                    for start in range(0,len(ids),3):
                        self.ensure(98)
                        for i,pid in enumerate(ids[start:start+3]):
                            self.photo(M+i*170,self.y,160,90,"before",pid)
                        self.y+=100
                    self.line(M,self.y,W-M,self.y);self.y+=9
                    continue
                if self.y+h+3>785:
                    self.start(self.chapter,self.heading,"Продолжение")
                    self.section_band(sec,h)
                y=self.y
                if item["status"]=="failed":
                    self.rect(M,y,CW,h,"#FFF1F2",r=3)
                yy=y+4
                for value,sz,font,color in blocks:
                    if value:
                        yy+=self.para(M+9,yy,value,tw,sz,font,color)+2
                self.text(W-M-9,y+8,label,8,"OpB",col,"right")
                ids=item.get("photo_ids", [item["photo_id"]] if item["photo_id"] else [])
                for i,pid in enumerate(ids):
                    self.photo(M+9+(i%5)*90,yy+2+(i//5)*50,80,44,"before",pid)
                self.line(M,y+h,W-M,y+h)
                self.y+=h+3
        self.flow("Оценка учитывает веса оценённых вопросов. Не применимые и информационные пункты исключаются.",size=9,color=MUTED)

    def corrections(self):
        self.start(4,"Контроль устранения","Фото до / после · статусы · сроки")
        c=self.r["corrections"]
        self.ensure(42)
        self.rect(M,self.y,CW,34,"#FFF3E0",r=5)
        self.para(M+10,self.y+8,f"Данные на момент формирования · нет доступных сведений: {c['unavailable']}",CW-20,9,color=AMBER)
        self.y+=45
        self.ensure(92)
        w=(CW-27)/4
        stats=c["statuses"]
        for i,(label,value) in enumerate((("ВСЕГО",len(self.r["violations"])),("ПРОСРОЧЕНО",c["overdue"]),("НА ПРОВЕРКЕ",stats.get("review",0)),("В РАБОТЕ",stats.get("in_progress",0)))):
            self.metric(M+i*(w+9),self.y,w,label,str(value),"доступные данные" if i else "нарушения")
        self.y+=90
        for v in self.r["violations"]:
            t=v["correction"]
            status=TASK_STATUS.get(t["status"],"Нет данных") if t else "Нет данных"
            overdue=bool(t and t["overdue"])
            color=RED if overdue else GREEN if t and t["status"]=="closed" else AMBER if t and t["status"]=="review" else DARK
            if overdue:status+=" · Просрочено"
            title=key_label(v["key"])+" · "+v["text"]
            th=self.paragraph(title,CW-28,11,"OpB").wrap(CW-28,H)[1]
            after=t["after_photo_ids"] if t else []
            info=status+" · Срок: "+date(t["due_at"] if t else None)
            h=th+130
            if h>540:
                self.flow(title,font="OpB")
                title="Фотоподтверждение";th=15;h=145
            self.ensure(h+10)
            y=self.y
            self.rect(M,y,CW,h,"#FFF1F2" if overdue else WHITE,LINE)
            self.rect(M,y,4,h,color,r=2)
            yy=y+10
            yy+=self.para(M+14,yy,title,CW-28,11,"OpB")+6
            self.para(M+14,yy,info,CW-28,9,"OpB",color)
            yy+=22
            self.line(M+14,yy,W-M-14,yy)
            yy+=8
            colw=(CW-38)/2
            for i,(kind,label,pid) in enumerate((
                ("before","ДО · фото аудитора",v["before_photo_id"]),
                ("after","ПОСЛЕ · последнее подтверждение",after[0] if after else None))):
                xx=M+14+i*(colw+10)
                self.text(xx,yy,label,8,"OpS",MUTED)
                self.photo(xx,yy+15,colw,57,kind,pid)
            if len(after)>1:
                self.text(W-M-14,yy+74,"Ещё фото: "+str(len(after)-1),8,color=MUTED,align="right")
            self.y+=h+10
            self.extra_before_photos(v)
        if not self.r["violations"]:self.flow("Корректирующие задачи не требуются.")

    def confirmation(self):
        self.start(5,"Подтверждение проверки","Идентификация отчёта и защищённая онлайн-версия")
        half=(CW-30)/2
        name=self.r["restaurant_name"]
        nh=self.paragraph(name,half,18,"OpB").wrap(half,H)[1]
        if nh>160:
            self.flow("РЕСТОРАН",size=9,font="OpS",color=MUTED)
            self.flow(name,size=20,font="OpB")
            self.flow(date(self.r["completed_at"]))
            self.flow("Аудитор: личность скрыта")
        else:
            height=max(108,nh+70)
            self.ensure(height+15)
            y=self.y
            self.rect(M,y,CW,height,LIGHT)
            self.text(M+12,y+11,"РЕСТОРАН",8,"OpS",MUTED)
            yy=y+28+self.para(M+12,y+28,name,half,18,"OpB")
            self.para(M+12,yy+7,date(self.r["completed_at"]),half,10,color=MUTED)
            xx=M+half+20
            self.text(xx,y+11,"АУДИТОР",8,"OpS",MUTED)
            self.para(xx,y+28,"Аудитор: личность скрыта",half,12,"OpB")
            self.para(xx,y+67,"Подтверждённая проверка",half,9,color=MUTED)
            self.y+=height+12
        self.flow("Отчёт WC-"+self.r["id"]+" · Сформирован "+date(self.r["generated_at"]),size=9,color=MUTED)
        self.y+=12
        self.flow("Защищённая онлайн-версия",size=15,font="OpB")
        self.ensure(155)
        y=self.y
        self.rect(M,y,CW,138,LIGHT)
        # Reconstruct the canonical link instead of trusting arbitrary report data.
        url=report_url(int(self.r["id"]))
        widget=QrCodeWidget(url,barLevel="M",barBorder=4)
        x0,y0,x1,y1=widget.getBounds()
        scale=110/(x1-x0)
        drawing=Drawing(110,110,transform=[scale,0,0,scale,-x0*scale,-y0*scale])
        drawing.add(widget)
        self.rect(M+12,y+12,114,114,WHITE,r=2)
        renderPDF.draw(drawing,self.c,M+14,H-y-124)
        xx=M+139
        self.para(xx,y+16,"Откройте онлайн-версию отчёта",CW-153,12,"OpB")
        self.para(xx,y+40,"Доступ только после входа в WOKKER CONTROL и проверки прав.",CW-153,10,color=MUTED)
        self.para(xx,y+78,url,CW-153,8,color=RED)
        self.c.linkURL(url,(M+12,H-y-126,W-M-12,H-y-12),relative=0,thickness=0)
        self.y+=155
        self.flow("Статусы корректирующих задач",size=15,font="OpB")
        for title,description,color in (
            ("Новая","Ожидает начала выполнения",MUTED),
            ("В работе","Нарушение устраняется","#326CCA"),
            ("На проверке","Ожидает подтверждения",AMBER),
            ("Закрыта","Устранение подтверждено",GREEN),
            ("Просрочено","Срок истёк, задача не закрыта",RED)):
            self.ensure(28)
            y=self.y
            self.rect(M,y+3,4,19,color,r=2)
            self.text(M+12,y+6,title,9,"OpB",color)
            self.para(M+143,y+6,description,CW-151,9,color=MUTED)
            self.line(M,y+27,W-M,y+27)
            self.y+=29
        self.flow("Первоначальный результат аудита не изменяется. Сведения об исправлениях актуальны на момент формирования.",size=9,color=MUTED)

    def run(self):
        self.cover();self.analytics();self.violations();self.details();self.corrections();self.confirmation()
        self.finish()
        return self.n


def render_operational_pdf(report,evidence=None):
    """Return generated PDF bytes. Caller is responsible for data authorization."""
    register_fonts()
    if report.get("schema_version")!="operational-3.0":
        raise ValueError("unsupported report schema")
    # Two passes keep total page counts accurate for arbitrarily long checklists.
    images=prepare_evidence(evidence)
    count_stream=BytesIO()
    c=canvas.Canvas(count_stream,pagesize=(W,H))
    count=Layout(c,report,None,images).run()
    c.save()
    output=BytesIO()
    c=canvas.Canvas(output,pagesize=(W,H))
    c.setTitle("WOKKER CONTROL — Operational 3.0")
    c.setAuthor("WOKKER CONTROL")
    if Layout(c,report,count,images).run()!=count:
        raise RuntimeError("unstable pagination")
    c.save()
    return output.getvalue()
