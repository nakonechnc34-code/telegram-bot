"""Pixel regression of the real, trusted-font PNG forecast cell."""
from datetime import datetime, timezone
from io import BytesIO

import pytest
from PIL import Image, ImageChops, ImageDraw

from utils import yandex_rating_image as g


def test_vendor_forecast_png_only_centered_number_and_missing_dash():
    at = datetime(2026, 12, 28, 12, 30, tzinfo=timezone.utc)
    rows = [
        {"name": "Альфа", "vendor": 44, "number_of_five_star_reviews": 12, "next_user_rating": 45},
        {"name": "Бета", "vendor": 46, "number_of_five_star_reviews": 3, "next_user_rating": 47},
        {"name": "Гамма", "vendor": 48, "number_of_five_star_reviews": 4, "next_user_rating": None},
    ]
    content = g.card(at, rows, include_maps=False)
    assert content.startswith(b"\x89PNG\r\n\x1a\n")
    image = Image.open(BytesIO(content)).convert("RGB")
    assert image.width == 1080
    assert content == g.card(at, [dict(rows[0], next_user_rating=46),
                                  dict(rows[1], next_user_rating=48), rows[2]], include_maps=False)
    # Entire interiors: a single, vertically centered count; no extra target text,
    # including no hidden marks in the old label position.
    for i, (value, size, ink) in enumerate((("—", 36, "#9096a0"),
                                            ("3", 31, "#252930"),
                                            ("12", 31, "#252930"))):
        top = 200 + i * 88
        cell = image.crop((720, top + 1, 1030, top + 88))
        expected = Image.new("RGB", cell.size, "#ffffff")
        ImageDraw.Draw(expected).text((855 - 720, 44 - 1), value, font=g.font(size, True),
                                     fill=ink, anchor="mm")
        assert ImageChops.difference(cell, expected).getbbox() is None
    # Retain exact validity requirements even though next rating is not displayed.
    for bad in (dict(rows[0], next_user_rating=51), dict(rows[0], next_user_rating="4,5"),
                dict(rows[0], number_of_five_star_reviews=0)):
        with pytest.raises(ValueError):
            g.card(at, [bad], include_maps=False)


def test_vendor_png_order_rating_then_confirmed_growth_then_name():
    at=datetime(2026,12,28,12,30,tzinfo=timezone.utc)
    def row(name,rating,needed,next_=47):
        return dict(name=name,vendor=rating,maps=45,
                    number_of_five_star_reviews=needed,next_user_rating=next_)
    rows=[row("Москва-Сити",46,21),row("Океания",46,14),
          row("Зета",46,12),row("Без прогноза",46,None),
          row("Кузьминки",46,12),row("Выше",47,30,48),
          row("Ниже",45,1,46),row("Нет рейтинга",None,None,None)]
    expected=["Выше","Зета","Кузьминки","Океания","Москва-Сити",
              "Без прогноза","Ниже","Нет рейтинга"]
    png=g.card(at,rows,include_maps=False)
    assert png==g.card(at,list(reversed(rows)),include_maps=False)
    image=Image.open(BytesIO(png)).convert("RGB")
    for i,name in enumerate(expected):
        top=200+i*88
        cell=image.crop((45,top+1,430,top+88))
        reference=Image.new("RGB",cell.size,"#ffffff")
        ImageDraw.Draw(reference).text((7,43),name,font=g.font(28),
                                       fill="#252930",anchor="lm")
        assert ImageChops.difference(cell,reference).getbbox() is None
    # The legacy Maps variant still preserves caller-supplied ordering.
    assert g.card(at,rows)!=g.card(at,list(reversed(rows)))
