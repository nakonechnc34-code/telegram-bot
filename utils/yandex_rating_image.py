"""Deterministic one-image daily digest; opens only trusted repository fonts."""
from io import BytesIO
from pathlib import Path
import json
from urllib import request, error
from uuid import uuid4
from PIL import Image, ImageDraw, ImageFont
from scripts.sales_telegram_demo import DemoError

ROOT=Path(__file__).resolve().parents[1]
FONT_DIR=ROOT/"assets"/"report-fonts"
WIDTH=1080
MARGIN=43
DARK_RED="#a31f2d"
YELLOW="#f9d744"
BEIGE="#f7ebce"
LIGHT_GREEN="#c0dfb1"
DARK_GREEN="#226b47"
MONTHS=("января","февраля","марта","апреля","мая","июня","июля","августа","сентября","октября","ноября","декабря")


def rating_style(value):
    if type(value) is not int or not 10<=value<=50:
        raise ValueError("invalid verified rating")
    if value<45:
        return DARK_RED,"#ffffff"
    if value==45:
        return YELLOW,"#715608"
    if value==46:
        return BEIGE,"#805b28"
    if value==47:
        return LIGHT_GREEN,"#28613c"
    return DARK_GREEN,"#ffffff"


def font(size,bold=False):
    return ImageFont.truetype(str(FONT_DIR/("NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf")),size)


def wrap(draw,value,f,max_width):
    if type(value) is not str or len(value)>180:
        raise ValueError("invalid restaurant label")
    words=" ".join(value.split()).split(" ")
    lines=[]
    line=""
    for word in words:
        if draw.textlength(word,font=f)>max_width:
            chunks=[]
            chunk=""
            for letter in word:
                if chunk and draw.textlength(chunk+letter,font=f)>max_width:
                    chunks.append(chunk)
                    chunk=""
                chunk+=letter
            if chunk:
                chunks.append(chunk)
        else:
            chunks=[word]
        for part in chunks:
            candidate=line+" "+part if line else part
            if line and draw.textlength(candidate,font=f)>max_width:
                lines.append(line)
                line=part
            else:
                line=candidate
    if line:
        lines.append(line)
    return lines or [""]


def card(at,rows,*,correction=False,observed_day=None,include_maps=True):
    """Fixed trusted fonts and primitives; no image files from source/customer data."""
    if len(rows)>100 or not rows:
        raise ValueError("invalid active restaurant count")
    namefont=font(28)
    titlefont=font(40,True)
    datefont=font(25)
    headerfont=font(22,True)
    ratefont=font(36,True)
    countfont=font(31,True)
    auxiliary=font(20)
    bannerfont=font(24,True)
    dummy=ImageDraw.Draw(Image.new("RGB",(1,1)))
    if type(include_maps) is not bool:raise ValueError("invalid source selection")
    if not include_maps:
        def vendor_order(row):
            rating=row["vendor"]
            needed=row.get("number_of_five_star_reviews")
            next_user=row.get("next_user_rating")
            confirmed=(type(needed) is int and needed>=1 and type(next_user) is int and 10<=next_user<=50)
            return (rating is None,-rating if type(rating) is int else 0,
                    not confirmed,needed if confirmed else 0,
                    row["name"].casefold() if isinstance(row["name"],str) else "")
        rows=sorted(rows,key=vendor_order)
    sources=(("vendor",405),("maps",625)) if include_maps else (("vendor",532),)
    forecast_x=892 if include_maps else 855
    labels=[wrap(dummy,r["name"],namefont,255 if include_maps else 355) for r in rows]
    heights=[max(78 if include_maps else 88,len(lines)*38+24) for lines in labels]
    foot=any(r[s] is None for r in rows for s,_ in sources) or any(r.get("number_of_five_star_reviews") is None or (not include_maps and r.get("next_user_rating") is None) for r in rows)
    total=200+sum(heights)+(86 if foot else 57)
    # Telegram sendPhoto width+height bound 10000 and limit 10MB.
    if WIDTH+total>9800:
        raise ValueError("digest too tall")
    img=Image.new("RGB",(WIDTH,total),"#ffffff")
    draw=ImageDraw.Draw(img)
    draw.text((MARGIN+2,29),"Уточнённая сводка" if correction else "Рейтинг ресторанов",font=titlefont,fill="#20242c")
    report_day=f"{at.day} {MONTHS[at.month-1]} {at.year}"
    if observed_day is not None and observed_day!=at.date():
        if not correction or observed_day<=at.date():
            raise ValueError("invalid correction observation day")
        date_label=f"На {observed_day.day} {MONTHS[observed_day.month-1]} {observed_day.year} · к отчёту {report_day}"
    else:
        date_label=report_day
    if draw.textlength(date_label,font=datefont)>WIDTH-2*MARGIN:
        raise ValueError("correction date label too wide")
    draw.text((MARGIN+2,84),date_label,font=datefont,fill="#68727e")
    draw.rounded_rectangle((808,38,1036,89),radius=15,fill="#eaf5ee")
    # The bundled Cyrillic font has no ≥ glyph. Draw the comparison mark as a vector to avoid tofu.
    plan_color="#216b48"
    left_width=draw.textlength("ПЛАН",font=bannerfont)
    right_width=draw.textlength("4,8",font=bannerfont)
    start=922-(left_width+right_width+36)/2
    draw.text((start,63),"ПЛАН",font=bannerfont,fill=plan_color,anchor="lm")
    mark=start+left_width+9
    draw.line(((mark,56),(mark+16,62),(mark,68)),fill=plan_color,width=3,joint="curve")
    draw.line(((mark,73),(mark+16,73)),fill=plan_color,width=3)
    draw.text((start+left_width+36,63),"4,8",font=bannerfont,fill=plan_color,anchor="lm")
    draw.rounded_rectangle((38,131,1042,200),radius=12,fill="#eef0f2")
    draw.text((52,152),"Ресторан",font=headerfont,fill="#4e5e6a")
    if include_maps:
        draw.text((405,155),"Яндекс.Доставка",font=headerfont,fill="#4e5e6a",anchor="mt")
        draw.text((625,155),"Яндекс.Карты",font=headerfont,fill="#4e5e6a",anchor="mt")
    else:
        draw.text((532,155),"Яндекс Еда",font=headerfont,fill="#4e5e6a",anchor="mt")
    draw.text((forecast_x,141),"Пятёрок",font=headerfont,fill="#4e5e6a",anchor="mt")
    draw.text((forecast_x,168),"для роста",font=headerfont,fill="#4e5e6a",anchor="mt")
    y=200
    for r,lines,height in zip(rows,labels,heights):
        centre=y+height//2
        text_y=centre-(len(lines)-1)*19
        for line in lines:
            draw.text((52,text_y),line,font=namefont,fill="#252930",anchor="lm")
            text_y+=38
        for source,cx in sources:
            n=r[source]
            if n is None:
                draw.text((cx,centre),"—",font=ratefont,fill="#9096a0",anchor="mm")
            else:
                fill,ink=rating_style(n)
                draw.rounded_rectangle((cx-77,centre-26,cx+77,centre+26),radius=10,fill=fill)
                draw.text((cx,centre),f"{n//10},{n%10}",font=ratefont,fill=ink,anchor="mm")
        needed=r.get("number_of_five_star_reviews")
        next_user=r.get("next_user_rating")
        if needed is None or next_user is None:
            draw.text((forecast_x,centre),"—",font=ratefont,fill="#9096a0",anchor="mm")
        elif include_maps:
            draw.text((forecast_x,centre),str(needed),font=countfont,fill="#252930",anchor="mm")
        else:
            if type(next_user) is not int or not 10<=next_user<=50 or type(needed) is not int or needed<1:
                raise ValueError("invalid verified forecast")
            draw.text((forecast_x,centre),str(needed),font=countfont,fill="#252930",anchor="mm")
        draw.line((MARGIN,y+height,WIDTH-MARGIN,y+height),fill="#e6eaee",width=1)
        y+=height
    draw.text((52,y+16),"Пятёрки — прогноз оценки пользователей Яндекс Еды.",font=auxiliary,fill="#68727e")
    if foot:
        draw.text((52,y+46),"— нет актуальных подтверждённых данных",font=auxiliary,fill="#68727e")
    out=BytesIO()
    img.save(out,format="PNG")
    content=out.getvalue()
    if len(content)>5_000_000:
        raise ValueError("digest image exceeds limit")
    return content


def send_photo(client,chat_id,topic_id,png):
    if type(chat_id) is not int or chat_id>=0 or type(topic_id) is not int or topic_id<=1:
        raise DemoError("Не задана отдельная тема группы.")
    if type(png) is not bytes or not png.startswith(b"\x89PNG\r\n\x1a\n") or len(png)>5_000_000:
        raise DemoError("Не подтверждён формат изображения.")
    # Same fixed Telegram endpoint, authenticated client and no-redirect opener
    # as existing Sales transport. No arbitrary URL, file path or guest data.
    boundary="wokker-"+uuid4().hex
    b=boundary.encode("ascii")
    parts=[]
    for name,value in (("chat_id",str(chat_id)),("message_thread_id",str(topic_id))):
        parts.append(b"--"+b+b"\r\nContent-Disposition: form-data; name=\""+name.encode()+b"\"\r\n\r\n"+value.encode()+b"\r\n")
    parts.append(b"--"+b+b"\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"ratings.png\"\r\nContent-Type: image/png\r\n\r\n"+png+b"\r\n")
    parts.append(b"--"+b+b"--\r\n")
    req=request.Request(f"https://api.telegram.org/bot{client.token}/sendPhoto",data=b"".join(parts),
        headers={"Content-Type":"multipart/form-data; boundary="+boundary},method="POST")
    try:
        with client.opener.open(req,timeout=20) as response:
            payload=json.loads(response.read(1048576))
    except (error.HTTPError,OSError,ValueError):
        raise DemoError("Отправка изображения не подтверждена.") from None
    result=payload.get("result") if isinstance(payload,dict) and payload.get("ok") is True else None
    if (not isinstance(result,dict) or type(result.get("message_id")) is not int or result["message_id"]<=0
            or result.get("chat",{}).get("id")!=chat_id or result.get("chat",{}).get("type")!="supergroup"
            or result.get("message_thread_id")!=topic_id or not isinstance(result.get("photo"),list) or not result["photo"]):
        raise DemoError("Telegram не подтвердил точную тему и изображение.")
    return result["message_id"]
