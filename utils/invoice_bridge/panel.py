"""Tk window for the separate synthetic portal queue. Never loads the user's inbox."""
import json
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import ttk, messagebox
from tkinter.scrolledtext import ScrolledText

from .client import Bridge, EVENTS, Loopback, originals, local_store
from .contract import META, SETS, check, sandbox_checks, strict_json, encode, validate
from .recognition import recognize, hints

NAVY,RED,BG,GRAY="#182334","#BD2035","#F5F6F9","#566579"
PHASE={"retake":"Нужен новый снимок","stored":"Проверить приём","review":"Сверить","uncertain":"Уточнить результат","returned":"Возвращено"}
LABELS=("Лист","Всего листов","Номер","Дата","Поставщик","Склад","Итог листа","Перенос","С начала","Общий итог")


def open_panel(app):
    view=getattr(app,"exchange",None)
    if view and view.winfo_exists():
        view.lift()
        return
    try:
        folder=Path(__file__).resolve().parent/"samples"
        app.exchange=Panel(app.root,Bridge(local_store(),Loopback(),folder))
    except Exception:
        messagebox.showwarning("Обмен","Защищённая очередь недоступна. Проверьте локальный профиль Windows.",
                               parent=app.root)


class Panel(tk.Toplevel):
    def __init__(self,parent,bridge,reader=recognize):
        super().__init__(parent,bg=BG)
        self.bridge,self.reader=bridge,reader
        self.title("WOKKER Накладные 0.9.2   ·   Обмен с учебным порталом")
        self.geometry("1180x800");self.minsize(975,640)
        self.protocol("WM_DELETE_WINDOW",self.close)
        self.busy=False
        self.cache={}
        self.dirty=False
        self.controls={}
        self.item=None
        top=self.bar(self)
        self.label(top,"Накладные",19,True).pack(side="left")
        self.label(top,"Точка А   /   Учебный портал   ·   iiko и DocsInBox выключены",10).pack(side="right")
        self.notice=tk.StringVar(self)
        tk.Label(self,textvariable=self.notice,bg="#FCECEF",fg="#982239",anchor="w",padx=14,pady=8,
                 wraplength=925,font=("Segoe UI",10)).pack(side="bottom",fill="x",padx=14,pady=(0,12))
        self.area=tk.Frame(self,bg="white")
        self.area.pack(fill="both",expand=True,padx=14,pady=(0,10))
        self.home()

    def label(self,parent,text,size=10,bold=False):
        return tk.Label(parent,bg=parent["bg"],text=text,fg=NAVY if bold else GRAY,
                        font=("Segoe UI",size,"bold" if bold else "normal"),anchor="w")

    def bar(self,p):
        b=tk.Frame(p,bg=p["bg"])
        b.pack(fill="x",padx=12,pady=8)
        return b

    def button(self,b,key,text,fn,primary=False,side="left"):
        ctl=tk.Button(b,text=text,command=lambda:self.action(fn),fg="white" if primary else NAVY,
                      bg=RED if primary else "#EDF0F5",relief="flat",cursor="hand2",borderwidth=0,
                      font=("Segoe UI",10,"bold"),padx=11,pady=7)
        ctl.pack(side=side,padx=3)
        self.controls[key]=ctl
        return ctl

    def action(self,fn):
        if self.busy:
            return
        try:
            fn()
        except ValueError as exc:
            self.notice.set(str(exc) if str(exc).startswith(("Проверьте","Перепишите","Сверьте","Число",
                "Строк","Нуж","На строку","Лист","Реквизиты","Заново","Количество","Не сходится",
                "Повтор","Такой","Откройте","Сначала","Запись")) else "Проверьте введённые данные.")
        except Exception:
            self.notice.set("Не удалось выполнить действие. Проверьте запись и перечитайте очередь.")

    def close(self):
        if not self.busy and self.allow_leave():
            self.destroy()

    def allow_leave(self):
        return not self.dirty or messagebox.askyesno("Не сохранено","Потерять изменения на этой странице?",
                                                     default="no",parent=self)

    def clear(self):
        for widget in self.area.winfo_children():
            widget.destroy()
        self.controls.clear()

    def home(self,note="Только учебные PNG. Сверка и возврат результата выполняются вручную."):
        rows=self.bridge.store.records()
        self.clear()
        self.item=None
        self.dirty=False
        self.notice.set(note)
        b=self.bar(self.area)
        self.button(b,"get","Получить задание",lambda:self.run(self.bridge.receive,self.received),True)
        self.button(b,"resume","Восстановить связь",lambda:self.run(self.bridge.reconnect,self.resumed))
        self.button(b,"history","Журнал",self.history)
        self.button(b,"reload","Обновить",self.home)
        self.button(b,"open","Открыть",self.choose,True,"right")
        self.label(b,f"Локально   {len(rows)}",10).pack(side="right",padx=8)
        self.records=rows
        t=self.tree=ttk.Treeview(self.area,columns=("n","source","pages","phase"),show="headings",selectmode="browse")
        for key,title,width in zip(t["columns"],("Задание","Привязка","Листов","Действие"),(150,240,100,240)):
            t.heading(key,text=title,anchor="w");t.column(key,width=width,anchor="w")
        for i,r in enumerate(rows):
            j=r["job"]
            t.insert("","end",iid=str(i),values=(j["job_id"][:8],"По заказу" if j["linked"] else "Без заказа",
                     len(r["pages"]),PHASE[r["phase"]]))
        t.pack(fill="both",expand=True,padx=14,pady=12)
        if rows:
            t.selection_set("0")
        t.bind("<Double-1>",lambda e:self.action(self.choose) if t.identify_row(e.y) else None)
        self.label(self.area,"После обрыва восстановите связь. Помощник проверит статусы и не отправит результаты повторно.").pack(anchor="w",padx=14,pady=12)

    def resumed(self,totals):
        note=(f"На сверку · {totals['review']}    Возвращено · {totals['returned']}    "
              f"Новый снимок · {totals['retake']}    Изменено · {totals['changed']}")
        self.home(note+("    Проверьте доступ и получите задание снова." if totals["changed"] else ""))

    def history(self):
        events=self.bridge.store.events()
        self.clear()
        bar=self.bar(self.area)
        self.button(bar,"back","← Очередь",self.home)
        self.label(bar,"Журнал обмена",14,True).pack(side="left",padx=10)
        table=ttk.Treeview(self.area,columns=("at","message"),show="headings")
        table.heading("at",text="Время UTC",anchor="w")
        table.heading("message",text="Событие",anchor="w")
        table.column("at",width=175,stretch=False)
        table.column("message",width=670)
        scroll=ttk.Scrollbar(self.area,command=table.yview)
        scroll.pack(side="right",fill="y")
        table.configure(yscrollcommand=scroll.set)
        for at,code in events:
            table.insert("","end",values=(at,EVENTS[code]))
        table.pack(fill="both",expand=True,padx=12,pady=12)
        self.notice.set("Последние 100 событий на этом ПК. Данные документов в журнал не записываются.")

    def run(self,fn,then,ocr=False):
        output=queue.Queue()
        self.busy=True
        if self.item and not ocr:
            for field in self.entries:
                field.configure(state="disabled")
            self.lines.configure(state="disabled")
        self.notice.set("WinRT читает листы локально…" if ocr else "Ожидаем подтверждение учебного сервера…")
        def task():
            try:
                output.put((True,fn()))
            except Exception as exc:
                output.put((False,exc))
        def poll():
            if output.empty():
                self.after(40,poll)
                return
            if self.item and not ocr:
                for field in self.entries:
                    field.configure(state="normal")
                self.lines.configure(state="normal")
            self.busy=False
            ok,value=output.get()
            if ok:
                self.action(lambda:then(value))
            elif ocr:
                self.action(lambda:self.bridge.store.record("ocr"))
                self.notice.set("WinRT недоступен. Переносите только читаемые значения с оригинала.")
            else:
                code=getattr(value,"status",None)
                note={400:"Поля расходятся с учебным оригиналом. Заново сверьте листы.",
                      403:"Нет доступа к этой точке.",409:"Задание или доступ изменились. Локальная запись сохранена."}
                self.action(lambda:self.home(note.get(code,"Ответ не подтверждён. Восстановите связь или откройте журнал.")))
        threading.Thread(target=task,daemon=True).start()
        self.after(40,poll)

    def received(self,item):
        if item is None:
            self.home("Новых заданий нет. Проверьте локальную очередь.")
        elif item["phase"]=="retake":
            self.home("Запрошен новый снимок. Поля и подтверждения не передавались.")
        elif item["phase"]=="returned":
            self.home("Сервер подтвердил возврат. Накладная не проведена.")
        else:
            self.edit(item)

    def choose(self):
        if not self.tree.selection():
            return
        item=self.records[int(self.tree.selection()[0])]
        if item["phase"] in ("stored","uncertain"):
            self.run(lambda:self.bridge.reconcile(item),self.received)
        elif item["phase"]=="review":
            self.edit(item)
        else:
            self.notice.set("Результат уже возвращён. Повтор запрещён.")

    def edit(self,item):
        images=originals(item["job"],self.bridge.folder)
        self.item=item
        self.images=images
        self.pages=item["pages"]
        self.marks=[None]*len(images)
        self.index=0
        self.zoom=2
        self.form()

    def form(self):
        self.clear()
        i=self.index
        b=self.bar(self.area)
        self.button(b,"back","← Очередь",lambda:self.allow_leave() and self.home())
        self.button(b,"prev","‹",lambda:self.step(-1))
        self.label(b,f"Лист  {i+1} / {len(self.pages)}",11,True).pack(side="left",padx=6)
        self.button(b,"next","›",lambda:self.step(1))
        self.button(b,"zoom","Масштаб",self.toggle)
        self.button(b,"ocr","Прочитать WinRT",self.ocr)
        self.button(b,"retake","Нужен новый снимок",self.request_retake)
        self.button(b,"save","Сохранить",self.save,side="right")
        footer=tk.Frame(self.area,bg="white")
        footer.pack(side="bottom",fill="x",padx=10,pady=9)
        self.button(footer,"mark","Сверить лист",self.mark,True)
        self.button(footer,"compare","Сравнить с учебной копией",self.compare)
        self.button(footer,"return","Вернуть в WOKKER",self.submit,True,"right")
        self.progress=self.label(footer,"",10,True)
        self.progress.pack(side="right",padx=6)
        body=tk.PanedWindow(self.area,orient="horizontal",sashwidth=7,bg=BG)
        body.pack(fill="both",expand=True,padx=10)
        left=tk.Frame(body,bg="white")
        body.add(left,minsize=340,width=520)
        self.canvas=cv=tk.Canvas(left,bg="#E8EBEF",highlightthickness=0)
        xs=ttk.Scrollbar(left,orient="horizontal",command=cv.xview)
        ys=ttk.Scrollbar(left,command=cv.yview)
        xs.pack(side="bottom",fill="x");ys.pack(side="right",fill="y")
        cv.configure(xscrollcommand=xs.set,yscrollcommand=ys.set)
        cv.pack(fill="both",expand=True)
        self.full=tk.PhotoImage(master=self,data=self.images[i],format="png")
        self.paint()
        right=tk.Frame(body,bg="white",padx=10)
        body.add(right,minsize=470)
        right.columnconfigure(1,weight=1)
        self.vars={}
        self.entries=[]
        for n,(k,label) in enumerate(zip(META,LABELS)):
            self.label(right,label).grid(row=n,column=0,sticky="w",pady=2)
            v=self.vars[k]=tk.StringVar(self,value=self.pages[i][k])
            self.entries.append(ttk.Entry(right,textvariable=v))
            self.entries[-1].grid(row=n,column=1,sticky="ew",pady=1)
            v.trace_add("write",self.change)
        self.label(right,"Артикул · товар · фасовка · ед. · кол-во · цена · сумма",10,True).grid(
            row=10,column=0,columnspan=2,sticky="w",pady=(9,1))
        self.label(right,"Разделяйте поля знаком ;   Каждая позиция с новой строки.",9).grid(
            row=11,column=0,columnspan=2,sticky="w")
        right.rowconfigure(12,weight=1)
        self.lines=ScrolledText(right,height=4,width=30,font=("Segoe UI",10),wrap="char")
        self.lines.grid(row=12,column=0,columnspan=2,sticky="nsew",pady=5)
        self.lines.insert("1.0","\n".join(";".join(r) for r in self.pages[i]["rows"]))
        self.lines.edit_modified(False)
        self.lines.bind("<<Modified>>",self.line_change)
        self.notice.set("Сверяйте с полным оригиналом. Отсутствующие на листе промежуточные суммы оставьте пустыми.")
        self.dirty=False
        self.progress_text()

    def paint(self):
        self.canvas.delete("all")
        self.picture=self.full.subsample(self.zoom)
        self.canvas.create_image(0,0,image=self.picture,anchor="nw")
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def toggle(self):
        self.zoom=1 if self.zoom==2 else 2
        self.paint()

    def line_change(self,event):
        if event.widget is self.lines and self.lines.edit_modified():
            self.lines.edit_modified(False)
            self.change()

    def change(self,*_):
        self.marks[self.index]=None
        self.dirty=True
        self.progress_text()
        self.notice.set("Изменения не сохранены. Сверьте этот лист заново.")

    def progress_text(self):
        count=sum(bool(m) for m in self.marks)
        self.progress.configure(text=f"Сверено  {count} / {len(self.marks)}")
        self.controls["return"].configure(state="normal" if all(self.marks) else "disabled")

    def sync(self):
        raw=self.lines.get("1.0","end-1c").splitlines()
        rows=[]
        for line in raw:
            cells=line.split(";")
            check(len(cells)<=7,"На строку нужны семь полей.")
            rows.append(cells+[""]*(7-len(cells)))
        new={k:v.get() for k,v in self.vars.items()}
        new["rows"]=rows
        self.pages[self.index]=new
        if self.marks[self.index]!=encode(new):
            self.marks[self.index]=None
        self.progress_text()

    def save(self):
        self.sync()
        self.item=self.bridge.store.save(self.item,pages=self.pages)
        self.dirty=False
        self.notice.set("Поля сохранены локально. После открытия потребуется новая сверка.")

    def step(self,delta):
        if 0<=self.index+delta<len(self.pages):
            self.save()
            self.index+=delta
            self.form()

    def mark(self):
        self.sync()
        p=self.pages[self.index]
        check(p["index"]==str(self.index+1) and p["count"]==str(len(self.pages)),
              "Проверьте печатные номера и общее число листов.")
        check(p["rows"] and all(p[k] for k in ("number","date","supplier")) and
              all(v.strip() for r in p["rows"] for v in r),"Сверьте реквизиты и каждую позицию.")
        if not messagebox.askyesno("Сверка страницы","Все поля, товары, единицы и суммы сверены с читаемым оригиналом?",
                                   parent=self,default="no"):
            return
        self.save()
        self.marks[self.index]=encode(p)
        self.progress_text()
        self.notice.set("Лист отмечен. Для возврата дополнительно проверяется весь документ.")

    def checked(self):
        self.sync()
        check(all(self.marks),"Сверьте каждый лист.")
        return validate(self.pages,SETS[self.item["job"]["sha256"]])

    def compare(self):
        result=self.checked()
        try:
            refs=strict_json((self.bridge.folder/"sandbox.json").read_bytes())
        except (OSError,ValueError):
            refs=None
        msg=[]
        names=dict(zip(META,LABELS))
        names.update(sku="Артикул",name="Товар",pack="Фасовка",unit="Единица",price="Цена",
                     qty="Количество",amount="Сумма строки",items="Состав",pages="Листы")
        for src,report in sandbox_checks(result,refs,self.item["job"]["sha256"]).items():
            text={"equal":"совпало","missing":"нет данных","different":"расхождение"}[report["state"]]
            msg.append(src+" — "+text+" "+", ".join(names[k] for k in report["fields"]))
        self.notice.set("Только локальные учебные копии. "+"   ·   ".join(msg))

    def request_retake(self):
        if not messagebox.askyesno("Снимок не читается",
                "Запросить новое фото в учебном портале? Текущая проверка завершится без передачи полей.",
                parent=self,default="no"):
            return
        self.save()
        item=self.item
        self.run(lambda:self.bridge.retake(item,confirmed=True),self.received)

    def submit(self):
        r=self.checked()
        if not messagebox.askyesno("Вернуть только учебный результат?",
                f"№ {r['number']}   ·   {r['date']}   ·   {len(r['items'])} поз.   ·   {r['total']} ₽\n"
                "В учебный портал будут переданы сверенные поля. Проведение выключено.",parent=self,default="no"):
            return
        item=self.item
        pages=json.loads(encode(self.pages))
        marks=tuple(self.marks)
        self.run(lambda:self.bridge.send(item,pages,approved=True,marks=marks),self.received)

    def ocr(self):
        sha=self.item["job"]["sha256"]
        if sha in self.cache:
            self.show_ocr(self.cache[sha])
        else:
            self.run(lambda:self.reader(self.images),self.show_ocr,ocr=True)

    def show_ocr(self,result):
        sha=self.item["job"]["sha256"]
        if sha not in self.cache and not result[1]:
            self.bridge.store.record("partial")
        self.cache[sha]=result
        replies,candidate=result
        pop=tk.Toplevel(self)
        pop.title("WinRT · предложения без подтверждения")
        pop.geometry("815x520")
        self.label(pop,"Все проходы совпали. Сверьте оригинал." if candidate else
                   "Есть пропуски или ошибки. Перенесите данные вручную с оригинала.",11,True).pack(pady=10)
        view=ScrolledText(pop,width=80,height=20,font=("Segoe UI",10))
        if not candidate:
            fields=hints(replies[self.index])
            if fields:
                view.insert("end","Совпало в 4 проходах · только для чтения\n")
                for key,label in zip(META,LABELS):
                    if key in fields:
                        view.insert("end",label+"  "+fields[key]+"\n")
                view.insert("end","\n")
        for i,lines in enumerate(replies[self.index],1):
            view.insert("end",f"Проход {i}\n"+"\n".join(lines)+"\n\n")
        view.configure(state="disabled")
        view.pack(fill="both",expand=True,padx=10,pady=10)
        if candidate:
            def use():
                if self.dirty or any(self.pages[self.index].values()):
                    self.notice.set("Перенос доступен только на пустой лист.")
                else:
                    self.pages[self.index]=json.loads(encode(candidate[self.index]))
                    self.form()
                    self.change()
                pop.destroy()
            self.button(pop,"suggest","Перенести предложения на пустой лист",use)
        pop.transient(self)
        pop.grab_set()
        self.notice.set("OCR не подтверждает поля. Сверьте с оригиналом.")
