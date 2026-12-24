from datetime import datetime,timezone
from html import escape
from urllib.parse import urlencode
import pytest
pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright
from utils.yandex_ui_browser import (DriverError,vendor_preflight,maps_preflight,ordinary_reload,
    fixture_maps_snapshot,fixture_vendor_orders,AUTO_ENABLED,TARGET_INTERVAL_MINUTES)

NOW=datetime(2026,12,24,7,tzinfo=timezone.utc)
VENDOR={f"p{i}":f"Synthetic address {i}" for i in range(15)}
MAPS={k:str(1234567000+i) for i,k in enumerate(VENDOR)}
KEY=b"x"*32
CARD=next(iter(MAPS.values()))
def share(card,ident="a"*26):
    return "https://yandex.com/maps/org/"+card+"/reviews?"+urlencode({"reviews[publicId]":ident,"utm_source":"synthetic"})

def vendor_html(total=2,issues=False):
    selection='<p>Выбрано ресторанов 15/15</p>'
    ui=''.join(f'<p>{label}</p>' for label in ("На рестораны","Все рестораны","Все сервисы","Все оценки","Все комментарии","Все статусы","23 – 23.12"))
    manifests=''.join(f'<p>{escape(v)}</p>' for v in VENDOR.values())
    parts=[]
    for service in ("Еда","Деливери"):
        parts.append(f'<section aria-label="Сервис: {service}" role="region"><p>Всего 1 отзывов</p><p>Показаны все записи</p>'
            f'<article><p>{VENDOR["p0"]}</p><a href="/unused-order">Заказ № 261224-0123456</a></article></section>')
    return '<html><body>'+ui+selection+f'<h2>Всего {total} отзыва на рестораны</h2><p>Статистика по вашим ресторанам в подписке</p><p>Всего 3</p>'+f'<section role="region" aria-label="Доказательство выбранных ресторанов">{manifests}</section>'+''.join(parts)+('<p>Доступ ограничен</p>' if issues else '')+'</body></html>'

def maps_html(bad=False):
    parts=[]
    for i,(restaurant,card) in enumerate(MAPS.items()):
        article=""
        if i==0:
            href=share("999" if bad else card)
            article=f'<article><p>Дата: 2026-12-24</p><p>Оценка: 5/5</p><a href="{escape(href,quote=True)}">Telegram</a></article>'
        parts.append(f'<section role="region" aria-label="Ресторан {restaurant}"><p>Карточка {card}</p><p>Всего {int(i==0)} отзывов</p><p>Показаны все записи</p>{article}</section>')
    return '<html><body>'+''.join(parts)+'</body></html>'

@pytest.fixture
def browser():
    with sync_playwright() as pw:
        b=pw.chromium.launch(headless=True)
        ctx=b.new_context()
        # Never reach external network: default abort.
        ctx.route("**/*",lambda route:route.abort())
        yield ctx
        ctx.close();b.close()

def test_rendered_vendor_15_point_fixture_two_service_order_namespaces(browser):
    page=browser.new_page();page.set_content(vendor_html())
    proof=fixture_vendor_orders(page,VENDOR,KEY)
    assert proof["visible_order_observations"]==2
    assert proof["service_counts"]=={"Еда":1,"Деливери":1}
    assert len(set(proof["order_hashes"]))==2 # same displayed order no, distinct service proof
    assert proof["feedback_id_verified"] is False and proof["alert_payload"] is False
    assert "261224-0123456" not in repr(proof) and "/unused-order" not in repr(proof)
    page.set_content(vendor_html(total=200))
    with pytest.raises(DriverError):fixture_vendor_orders(page,VENDOR,KEY)
    page.set_content(vendor_html().replace("Показаны все записи","Посмотреть ещё",1))
    with pytest.raises(DriverError):fixture_vendor_orders(page,VENDOR,KEY)
    page.set_content(vendor_html().replace("Synthetic address 14","Different point"))
    with pytest.raises(DriverError):fixture_vendor_orders(page,VENDOR,KEY)

def test_rendered_maps_full_15_card_fixture_contract(browser):
    page=browser.new_page();page.set_content(maps_html())
    one=fixture_maps_snapshot(page,MAPS,KEY,NOW)
    two=fixture_maps_snapshot(page,MAPS,KEY,NOW)
    assert len(one["coverage"])==15 and one["snapshot"]["expected_count"]==1
    assert one["snapshot"]["reviews"][0]["source_hash"]==two["snapshot"]["reviews"][0]["source_hash"]
    assert "a"*26 not in repr(one) and "yandex.com" not in repr(one)
    page.set_content(maps_html(bad=True))
    with pytest.raises((DriverError,ValueError)):fixture_maps_snapshot(page,MAPS,KEY,NOW)
    page.set_content(maps_html().replace("Показаны все записи","Посмотреть ещё",1))
    with pytest.raises(DriverError):fixture_maps_snapshot(page,MAPS,KEY,NOW)

def test_live_preflight_functions_on_intercepted_synthetic_pages_never_network(browser):
    page=browser.new_page();calls=[]
    def mock(route):
        calls.append("visible_document");route.fulfill(status=200,content_type="text/html; charset=utf-8",body=vendor_html(total=62))
    page.route("https://vendor.yandex.ru/feedback/places",mock)
    page.goto("https://vendor.yandex.ru/feedback/places")
    before=vendor_preflight(page,15)
    ordinary_reload(page,"vendor")
    after=vendor_preflight(page,15)
    assert before==after and len(calls)==2 and after["visible_total"]==62
    assert not after["publication_date_verified"] and not after["full_coverage_verified"] and not after["feedback_id_verified"]
    page.set_content(vendor_html(total=62,issues=True))
    with pytest.raises(DriverError):vendor_preflight(page,15)
    assert AUTO_ENABLED is False and TARGET_INTERVAL_MINUTES==5

def test_visible_maps_share_href_without_navigation(browser):
    page=browser.new_page();calls=[]
    url="https://yandex.com/maps/org/"+CARD+"/reviews/"
    href="https://t.me/share/url?"+urlencode({"url":share(CARD),"text":"synthetic"})
    def mock(route):
        calls.append("visible_document")
        route.fulfill(status=200,content_type="text/html; charset=utf-8",body=f'<a href="{escape(href,quote=True)}">Telegram</a>')
    page.route(url,mock);page.goto(url)
    proof=maps_preflight(page,CARD,KEY)
    assert proof["card_identity_verified"] and not proof["full_coverage_verified"]
    assert "a"*26 not in repr(proof) and "t.me" not in repr(proof) and len(calls)==1
    page.set_content(f'<a href="{escape(share("999"),quote=True)}">Telegram</a>')
    with pytest.raises(DriverError):maps_preflight(page,CARD,KEY)
    page.set_content(f'<a style="display:none" href="{escape(share(CARD),quote=True)}">Telegram</a>')
    with pytest.raises(DriverError):maps_preflight(page,CARD,KEY)
