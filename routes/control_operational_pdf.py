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

from reportlab.lib.colors import HexColor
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


def register_fonts():
    with FONT_LOCK:
        for name,style in (("OpR","Regular"),("OpB","Bold"),("OpS","Medium")):
            if name in pdfmetrics.getRegisteredFontNames():
                continue
            path=Path("/usr/share/fonts/truetype/noto")/("NotoSans-"+style+".ttf")
            if not path.is_file() and style=="Medium":
                path=Path("/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf")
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


def key_label(key):
    try:
        return ".".join(str(int(v)+1) for v in key.split(":"))
    except (ValueError,AttributeError):
        return str(key)


class Layout:
    def __init__(self,c,report,total):
        self.c,self.r,self.total=c,report,total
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

    def brand(self):
        self.rect(M,30,27,27,RED,r=6)
        self.text(M+13.5,35,"В",20,"OpB",WHITE,"center")
        self.text(M+36,32,"ВОККЕР",12,"OpB")
        self.text(M+36,46,"CONTROL",9,"OpB",RED)
        self.text(W-M,36,"ОТЧЁТ · WC-"+self.r["id"],8,"OpS",MUTED,"right")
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
        self.text(M+235,yy+83,number(r["previous_score"])+" / "+number(r["score"]),10,"OpS")
        self.text(M+235,yy+103,"Одинаковая версия чек-листа",8,color=MUTED)
        y=yy+139;w=(CW-27)/4
        stats=r["summary"]
        network=r.get("network_comparison") or {}
        rank=network.get("rank")
        for i,(l,v,n) in enumerate((
            ("НАРУШЕНИЯ",len(r["violations"]),f"{r['critical_count']} критических"),
            ("ОЦЕНЕНО",stats["passed"]+stats["failed"],"пунктов"),
            ("ФОТО",r["photo_count"],"из проверки"),("РЕЙТИНГ",f"{rank} из {network['scored_restaurants']}" if rank is not None else "—","Сопоставимые рестораны" if rank is not None else "Нет данных"))):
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
        self.flow("Оценка по разделам",size=15,font="OpB")
        for i,sec in enumerate(r["sections"]):
            self.ensure(60)
            score=sec["score"]
            label_h=self.para(M,self.y,sec["title"],CW-80,10,"OpS")
            self.text(W-M,self.y,number(score),13,"OpB",DARK,"right")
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
        for v in self.r["violations"]:
            self.ensure(100)
            self.flow(key_label(v["key"])+" · "+v["section"]+(" · Критическое" if v["critical"] else ""),font="OpB",color=RED)
            self.flow(v["text"],size=11,font="OpB")
            if v["comment"]:self.flow("Комментарий аудитора: "+v["comment"],color=MUTED)
            repeat=v.get("repeat")
            label="нет данных"
            if repeat and repeat["previous_failed"] is True:
                label=("не менее " if repeat["lower_bound"] else "")+str(repeat["consecutive"])+" подряд"
            elif repeat and repeat["previous_failed"] is False:
                label="не повторяется"
            self.flow("Фото: "+("приложено к проверке" if v["before_photo_id"] else "нет данных")+
                      " · Повторность: "+label,size=9,color=MUTED)
            self.line(M,self.y,W-M,self.y);self.y+=12
        if not self.r["violations"]:self.flow("Нарушений не выявлено.")

    def details(self):
        self.start(3,"Полные результаты","Все пункты чек-листа")
        for sec in self.r["sections"]:
            self.ensure(70)
            self.flow(sec["title"]+" · "+number(sec["score"]),size=13,font="OpB")
            for item in sec["items"]:
                label,col=STATUS.get(item["status"],STATUS["unknown"])
                self.ensure(62)
                self.flow(key_label(item["key"])+" · "+item["text"],font="OpS")
                self.flow(label,size=9,font="OpB",color=col)
                if item["type"] not in ("yes_no_na","photo") and item["value"] is not None:
                    self.flow("Ответ: "+str(item["value"]),size=9)
                if item["comment"]:self.flow(item["comment"],size=9,color=MUTED)
                if item["photo_id"]:self.flow("Фото приложено",size=8,color=MUTED)
                self.line(M,self.y,W-M,self.y);self.y+=9
        self.flow("Оценка учитывает веса оценённых вопросов. Не применимые и информационные пункты исключаются.",size=9,color=MUTED)

    def corrections(self):
        self.start(4,"Контроль устранения","Фото до / после · статусы · сроки")
        c=self.r["corrections"]
        self.flow(f"Просрочено доступных задач: {c['overdue']} · Нет сведений: {c['unavailable']}",font="OpB",color=RED)
        for v in self.r["violations"]:
            self.ensure(145)
            t=v["correction"]
            self.flow(key_label(v["key"])+" · "+v["text"],font="OpB")
            status=TASK_STATUS.get(t["status"],"Нет данных") if t else "Нет данных"
            if t and t["overdue"]:status+=" · Просрочено"
            self.flow(status+" · Срок: "+date(t["due_at"] if t else None),font="OpB",color=RED if t and t["overdue"] else MUTED)
            self.ensure(76)
            for i,(label,sub) in enumerate((
                ("ДО · фото аудитора","Приложено" if v["before_photo_id"] else "Фото отсутствует"),
                ("ПОСЛЕ · подтверждение",f"Фото: {len(t['after_photo_ids'])}" if t and t["after_photo_ids"] else "Нет данных"))):
                xx=M+i*(CW/2+4)
                self.rect(xx,self.y,CW/2-4,63,LIGHT)
                self.text(xx+10,self.y+10,label,8,"OpS",MUTED)
                self.text(xx+10,self.y+31,sub,9)
            self.y+=78
        if not self.r["violations"]:self.flow("Корректирующие задачи не требуются.")

    def confirmation(self):
        self.start(5,"Подтверждение проверки","Идентификация отчёта и защищённая онлайн-версия")
        self.flow("РЕСТОРАН",size=9,font="OpS",color=MUTED)
        self.flow(self.r["restaurant_name"],size=20,font="OpB")
        self.flow(date(self.r["completed_at"]))
        self.flow("Аудитор: личность скрыта")
        self.flow("Отчёт WC-"+self.r["id"]+" · Сформирован "+date(self.r["generated_at"]))
        self.y+=12
        self.flow("Защищённая онлайн-версия",size=15,font="OpB")
        self.rect(M,self.y,CW,110,LIGHT)
        self.para(M+14,self.y+15,"QR-код недоступен: защищённая онлайн-версия ещё не подключена.",CW-28,11,"OpS")
        self.y+=127
        self.flow("Статусы корректирующих задач",size=15,font="OpB")
        for label in ("Новая — ожидает начала выполнения","В работе — нарушение устраняется",
                      "На проверке — ожидает подтверждения","Закрыта — устранение подтверждено",
                      "Просрочено — срок истёк, задача не закрыта"):
            self.flow(label,color=MUTED)
        self.flow("Первоначальный результат аудита не изменяется. Сведения об исправлениях актуальны на момент формирования.",size=9,color=MUTED)

    def run(self):
        self.cover();self.analytics();self.violations();self.details();self.corrections();self.confirmation()
        self.finish()
        return self.n


def render_operational_pdf(report):
    """Return generated PDF bytes. Caller is responsible for data authorization."""
    register_fonts()
    if report.get("schema_version")!="operational-3.0":
        raise ValueError("unsupported report schema")
    # Two passes keep total page counts accurate for arbitrarily long checklists.
    count_stream=BytesIO()
    c=canvas.Canvas(count_stream,pagesize=(W,H))
    count=Layout(c,report,None).run()
    c.save()
    output=BytesIO()
    c=canvas.Canvas(output,pagesize=(W,H))
    c.setTitle("WOKKER CONTROL — Operational 3.0")
    c.setAuthor("WOKKER CONTROL")
    if Layout(c,report,count).run()!=count:
        raise RuntimeError("unstable pagination")
    c.save()
    return output.getvalue()
