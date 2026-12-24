"""Deterministic one-image daily digest; opens only trusted repository fonts."""
from io import BytesIO
from pathlib import Path
import math
import json
from urllib import request, error
from uuid import uuid4
from PIL import Image, ImageDraw, ImageFont
from scripts.sales_telegram_demo import DemoError

ROOT=Path(__file__).resolve().parents[1]
FONT_DIR=ROOT/"assets"/"report-fonts"
WIDTH=1280
MARGIN=44
DARK_RED="#9e2338"
YELLOW="#f0c63a"
WHITE="#ffffff"
WHITE_OUTLINE="#a0a5ae"
LIGHT_GREEN="#83c983"
DARK_GREEN="#21763e"


def star_style(value):
    if type(value) is not int or not 10<=value<=50:
        raise ValueError("invalid verified rating")
    if value<45:
        return DARK_RED,DARK_RED
    if value==45:
        return YELLOW,YELLOW
    if value==46:
        return WHITE,WHITE_OUTLINE
    if value==47:
        return LIGHT_GREEN,LIGHT_GREEN
    return DARK_GREEN,DARK_GREEN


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


def draw_star(draw,cx,cy,fill,outline):
    points=[]
    for n in range(10):
        radius=23 if n%2==0 else 10
        angle=math.radians(-90+n*36)
        points.append((round(cx+radius*math.cos(angle)),round(cy+radius*math.sin(angle))))
    draw.polygon(points,fill=fill,outline=outline,width=3)


def card(at,rows):
    """Fixed trusted fonts and primitives; no image files from source/customer data."""
    if len(rows)>100 or not rows:
        raise ValueError("invalid active restaurant count")
    namefont=font(29)
    titlefont=font(47,True)
    datefont=font(28)
    headerfont=font(27,True)
    ratefont=font(35,True)
    auxiliary=font(22)
    dummy=ImageDraw.Draw(Image.new("RGB",(1,1)))
    labels=[wrap(dummy,r["name"],namefont,414) for r in rows]
    heights=[max(65,len(lines)*40+24) for lines in labels]
    foot=any(r[s] is None for r in rows for s in ("vendor","maps")) or any(r.get("number_of_five_star_reviews") is None for r in rows)
    total=226+sum(heights)+(104 if foot else 62)
    # Telegram sendPhoto width+height bound 10000 and limit 10MB.
    if WIDTH+total>9800:
        raise ValueError("digest too tall")
    img=Image.new("RGB",(WIDTH,total),"#ffffff")
    draw=ImageDraw.Draw(img)
    draw.text((MARGIN,28),"Рейтинги ресторанов",font=titlefont,fill="#21242a")
    draw.text((MARGIN,96),at.strftime("%d.%m.%Y"),font=datefont,fill="#677080")
    draw.rounded_rectangle((MARGIN,149,WIDTH-MARGIN,216),radius=10,fill="#f3f5f7")
    draw.text((MARGIN+12,164),"Ресторан",font=headerfont,fill="#333943")
    draw.text((584,164),"Яндекс Еда",font=headerfont,fill="#333943",anchor="mt")
    draw.text((840,164),"Яндекс Карты",font=headerfont,fill="#333943",anchor="mt")
    draw.text((1102,157),"До следующей",font=font(23,True),fill="#333943",anchor="mt")
    draw.text((1102,187),"оценки",font=font(23,True),fill="#333943",anchor="mt")
    y=226
    for r,lines,height in zip(rows,labels,heights):
        centre=y+height//2
        text_y=centre-(len(lines)*40)//2
        for line in lines:
            draw.text((MARGIN+12,text_y),line,font=namefont,fill="#252930")
            text_y+=40
        for source,cx in (("vendor",584),("maps",840)):
            n=r[source]
            if n is None:
                draw.text((cx,centre),"—",font=ratefont,fill="#9096a0",anchor="mm")
            else:
                style=star_style(n)
                draw_star(draw,cx-44,centre,*style)
                draw.text((cx-8,centre),f"{n//10},{n%10}",font=ratefont,fill="#252930",anchor="lm")
        needed=r.get("number_of_five_star_reviews")
        next_user=r.get("next_user_rating")
        needed_text=f"{needed} × 5 → {next_user//10},{next_user%10}" if needed is not None and next_user is not None else "—"
        draw.text((1102,centre),needed_text,font=font(25,True),fill="#252930" if needed_text!="—" else "#9096a0",anchor="mm")
        draw.line((MARGIN,y+height,WIDTH-MARGIN,y+height),fill="#e8eaef",width=2)
        y+=height
    draw.text((MARGIN,y+13),"До следующей оценки: число пятёрок и прогноз рейтинга пользователей Яндекс Еды",font=auxiliary,fill="#677080")
    if foot:
        draw.text((MARGIN,y+45),"— нет актуальных подтверждённых данных",font=auxiliary,fill="#677080")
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
