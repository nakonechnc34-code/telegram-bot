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
MARGIN=54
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


def card(at,rows):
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
    bannerfont=font(26,True)
    dummy=ImageDraw.Draw(Image.new("RGB",(1,1)))
    labels=[wrap(dummy,r["name"],namefont,255) for r in rows]
    heights=[max(78,len(lines)*38+24) for lines in labels]
    foot=any(r[s] is None for r in rows for s in ("vendor","maps")) or any(r.get("number_of_five_star_reviews") is None for r in rows)
    total=207+sum(heights)+(180 if foot else 150)
    # Telegram sendPhoto width+height bound 10000 and limit 10MB.
    if WIDTH+total>9800:
        raise ValueError("digest too tall")
    img=Image.new("RGB",(WIDTH,total),"#f2f2f3")
    draw=ImageDraw.Draw(img)
    draw.rounded_rectangle((24,24,WIDTH-24,total-24),radius=28,fill="#ffffff")
    draw.text((MARGIN,41),"Рейтинг ресторанов",font=titlefont,fill="#20242c")
    draw.text((MARGIN,95),f"{at.day} {MONTHS[at.month-1]} {at.year}",font=datefont,fill="#68727e")
    draw.line((MARGIN,145,WIDTH-MARGIN,145),fill="#e1e5e9",width=2)
    draw.text((MARGIN+2,170),"Ресторан",font=headerfont,fill="#4e5e6a")
    draw.text((417,173),"Яндекс.Доставка",font=headerfont,fill="#4e5e6a",anchor="mt")
    draw.text((646,173),"Яндекс.Карты",font=headerfont,fill="#4e5e6a",anchor="mt")
    draw.text((890,162),"Пятёрок",font=headerfont,fill="#4e5e6a",anchor="mt")
    draw.text((890,188),"для роста",font=headerfont,fill="#4e5e6a",anchor="mt")
    y=207
    for r,lines,height in zip(rows,labels,heights):
        centre=y+height//2
        text_y=centre-(len(lines)-1)*19
        for line in lines:
            draw.text((MARGIN+4,text_y),line,font=namefont,fill="#252930",anchor="lm")
            text_y+=38
        for source,cx in (("vendor",417),("maps",646)):
            n=r[source]
            if n is None:
                draw.text((cx,centre),"—",font=ratefont,fill="#9096a0",anchor="mm")
            else:
                fill,ink=rating_style(n)
                draw.rounded_rectangle((cx-81,centre-27,cx+81,centre+27),radius=10,fill=fill)
                draw.text((cx,centre),f"{n//10},{n%10}",font=ratefont,fill=ink,anchor="mm")
        needed=r.get("number_of_five_star_reviews")
        next_user=r.get("next_user_rating")
        if needed is None or next_user is None:
            draw.text((890,centre),"—",font=ratefont,fill="#9096a0",anchor="mm")
        else:
            draw.text((890,centre),str(needed),font=countfont,fill="#252930",anchor="mm")
        draw.line((MARGIN,y+height,WIDTH-MARGIN,y+height),fill="#e6eaee",width=1)
        y+=height
    draw.rounded_rectangle((MARGIN,y+12,WIDTH-MARGIN,y+78),radius=14,fill="#eaf5ee")
    draw.text((MARGIN+24,y+44),"План выполнен при рейтинге от 4,8",font=bannerfont,fill="#216b48",anchor="lm")
    draw.text((MARGIN,y+95),"Пятёрки — прогноз оценки пользователей Яндекс Еды.",font=auxiliary,fill="#68727e")
    if foot:
        draw.text((MARGIN,y+125),"— нет актуальных подтверждённых данных",font=auxiliary,fill="#68727e")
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
