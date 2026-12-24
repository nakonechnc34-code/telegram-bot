"""Headed operator-assisted browser proof. No source login automation or API.

Only exact observed visible labels are read in the actual preflight path.
Synthetic DOM fixtures additionally exercise whole-list/card parsing; their
container selectors are NOT asserted to be production Vendor/Maps selectors.
No raw session, guest text, order URL/number, share URL or author ID exported.
"""
from datetime import datetime,timedelta
from pathlib import Path
from urllib.parse import urlsplit
import json
import re
from . import yandex_collector_contract as c

VENDOR_RE=re.compile(r"^Всего\s+(\d{1,4})\s+отзыв(?:ов|а)?\s+на рестораны$")
ORDER_RE=re.compile(r"^Заказ\s*№\s*([0-9]{6}-[0-9]{7})$")
VENDOR_HOSTS={"vendor.yandex.ru","vendor.eda.yandex"}
MAPS_HOSTS={"yandex.com","yandex.ru","yandex.by"}
SERVICE_LABELS={"Еда":"eda","Деливери":"delivery"}
TARGET_INTERVAL_MINUTES=5
AUTO_ENABLED=False


class DriverError(ValueError):
    """Fixed safe code only, never provider/raw selector exception details."""


def _visible(loc):
    # All locators still must satisfy visible, unique exact semantic match.
    return [loc.nth(i) for i in range(loc.count()) if loc.nth(i).is_visible()]


def _one(loc,code="visible_label_unverified"):
    found=_visible(loc)
    if len(found)!=1:raise DriverError(code)
    return found[0]


def _label(page,label):
    return _one(page.get_by_text(label,exact=True))


def _visible_text(loc):
    return loc.inner_text().strip()


def _guard_origin(page,source,card=None):
    raw=urlsplit(page.url)
    # Never output page URL (may contain opaque parameters).
    if raw.scheme!="https" or raw.username or raw.password or raw.port not in (None,443):
        raise DriverError("re_auth_or_origin_unverified")
    if source=="vendor":
        if raw.hostname not in VENDOR_HOSTS or raw.path.rstrip("/")!="/feedback/places":
            raise DriverError("re_auth_or_origin_unverified")
    elif source=="maps":
        if raw.hostname not in MAPS_HOSTS or not re.fullmatch(r"/maps/org/(?:[a-z0-9_-]+/)?"+re.escape(card)+r"/reviews/?",raw.path):
            raise DriverError("card_identity_unverified")
    else:raise DriverError("source_unverified")


def _blockers(page):
    # Visible words only; no reading page body/raw customer content. A
    # challenge or provider restriction stops, no retries or interactions.
    for pattern in (r"^Войдите в аккаунт$",r"^Войти в Яндекс ID$",r"^Подтвердите, что вы не робот$",
                    r"^Вы не робот\??$",r"^Captcha$",r"^Access denied$",r"^Доступ ограничен$",
                    r"^Слишком много запросов$",r"^Too Many Requests$"):
        if _visible(page.get_by_text(re.compile(pattern,re.I))):
            raise DriverError("re_auth_or_activity_blocked")


def _vendor_summary(page,expected_points,fixture=False):
    if not fixture:_guard_origin(page,"vendor")
    _blockers(page)
    if type(expected_points) is not int or expected_points<1:raise DriverError("coverage_unverified")
    for label in ("На рестораны","Все сервисы","Все оценки","Все комментарии","Все статусы"):
        _label(page,label)
    # Exact visible selected count; never infer all-point selection from
    # header 'Все рестораны' alone. Owner may need to open selection panel.
    _label(page,"Все рестораны")
    selection=re.compile(r"^Выбрано ресторанов\s+"+str(expected_points)+r"/"+str(expected_points)+r"$")
    _one(page.get_by_text(selection),"point_selection_unverified")
    total=_one(page.get_by_text(VENDOR_RE),"free_visible_total_unverified")
    m=VENDOR_RE.fullmatch(_visible_text(total))
    if not m:raise DriverError("free_visible_total_unverified")
    n=int(m.group(1))
    if n>=200:raise DriverError("visible_comment_cap")
    period=_one(page.get_by_text(re.compile(r"^(?:За день|Последние 3 дня|\d{1,2}\s*[-–]\s*\d{1,2}\.\d{2})$")),
                "visible_period_unverified")
    return {"source":"vendor","state":"visible_proof_only","selected_count":expected_points,
            "visible_total":n,"visible_period":_visible_text(period),"service_filter":"Все сервисы",
            "publication_date_verified":False,"full_coverage_verified":False,"feedback_id_verified":False}


def vendor_preflight(page,expected_points):
    """Actual read-only, one-shot. Owner manually selects filters; no guessed
    DOM card selectors or full coverage/identity assertions. No refresh loop.
    """
    try:return _vendor_summary(page,expected_points)
    except DriverError:raise
    except Exception:raise DriverError("visible_source_unavailable") from None


def ordinary_reload(page,source,card=None):
    """One explicit operator-requested ordinary reload; no auto retries."""
    try:
        _guard_origin(page,source,card);_blockers(page)
        page.reload(wait_until="domcontentloaded",timeout=30000)
        _guard_origin(page,source,card);_blockers(page)
    except DriverError:raise
    except Exception:raise DriverError("source_reload_failed") from None


def _share_visible_hash(page,card,key):
    if type(key) is not bytes or len(key)!=32:raise DriverError("stable_local_key_required")
    # Operator opens the ordinary Share popup for one public review. Read
    # only a visible Telegram-link href; never click it or query hidden API.
    try:
        item=_one(page.get_by_role("link",name=re.compile(r"^Telegram$",re.I)),"review_share_unverified")
        if not item.is_visible():raise DriverError("review_share_unverified")
        href=item.get_attribute("href")
        if type(href) is not str:raise DriverError("review_share_unverified")
        # UI share link can wrap the public review URL in a Telegram share
        # destination. Only exact documented wrapper shape, never open it.
        parsed=urlsplit(href)
        if parsed.scheme=="https" and parsed.hostname=="t.me" and parsed.path=="/share/url":
            from urllib.parse import parse_qsl
            params=parse_qsl(parsed.query,strict_parsing=True)
            urls=[v for k,v in params if k=="url"]
            if len(urls)!=1 or any(k not in ("url","text") for k,v in params):
                raise DriverError("review_share_unverified")
            href=urls[0]
        ident=c.maps_public_review_id(href,card)
        return c.stable_hash(key,"maps",card,ident)
    except DriverError:raise
    except (ValueError,TypeError,AttributeError):raise DriverError("review_share_unverified") from None


def maps_preflight(page,card,key):
    try:
        _guard_origin(page,"maps",card);_blockers(page)
        digest=_share_visible_hash(page,card,key)
        # Not a full snapshot: date/rating/coverage not asserted.
        return {"source":"maps","state":"visible_proof_only","card_identity_verified":True,
                "review_share_hash":digest,"full_coverage_verified":False}
    except DriverError:raise
    except Exception:raise DriverError("visible_source_unavailable") from None


def fixture_vendor_orders(page,mapping,key):
    """Full parsing of synthetic rendered fixture only; no live selectors.
    Separate per-service passes, no order number promoted to review ID.
    """
    if not page.url.startswith("about:blank"):raise DriverError("fixture_only")
    c.manifest_keys(mapping)
    _vendor_summary(page,len(mapping),fixture=True)
    view=_one(page.get_by_role("region",name="Доказательство выбранных ресторанов",exact=True))
    for label in mapping.values():_label(view,label)
    areas=_visible(page.get_by_role("region",name=re.compile(r"^Сервис: (Еда|Деливери)$")))
    if len(areas)!=2:raise DriverError("service_coverage_unverified")
    seen=set();counts={}
    for service in SERVICE_LABELS:
        area=_one(page.get_by_role("region",name="Сервис: "+service,exact=True))
        _label(area,"Показаны все записи")
        if _visible(area.get_by_text("Посмотреть ещё",exact=True)):raise DriverError("pagination_incomplete")
        total_text=_visible_text(_one(area.get_by_text(re.compile(r"^Всего \d{1,4} отзывов$"))))
        total=int(re.search(r"\d+",total_text).group())
        articles=_visible(area.get_by_role("article"))
        if total>=200 or len(articles)!=total:raise DriverError("coverage_unverified")
        count=0
        for article in articles:
            point=[(k,v) for k,v in mapping.items() if _visible(article.get_by_text(v,exact=True))]
            if len(point)!=1:raise DriverError("point_identity_unverified")
            k,v=point[0]
            link=_one(article.get_by_role("link",name=ORDER_RE),"visible_order_unverified")
            order=ORDER_RE.fullmatch(_visible_text(link))
            if not order:raise DriverError("visible_order_unverified")
            order=order.group(1)
            try:datetime(2000+int(order[:2]),int(order[2:4]),int(order[4:6]))
            except ValueError:raise DriverError("visible_order_unverified") from None
            # This is an order observation, not a review identifier.
            digest=c.stable_hash(key,"vendor",v,SERVICE_LABELS[service]+":order-observation:"+order)
            if digest in seen:raise DriverError("ambiguous_order_comment")
            seen.add(digest);count+=1
        counts[service]=count
    # A union total is a separate independent observation, never add it
    # again. Exact synthetic per-service disjoint scopes must match union.
    if sum(counts.values())!=_vendor_summary(page,len(mapping),fixture=True)["visible_total"]:
        raise DriverError("service_coverage_unverified")
    return {"source":"vendor","visible_order_observations":sum(counts.values()),
            "service_counts":counts,"order_hashes":sorted(seen),"feedback_id_verified":False,
            "alert_payload":False}


def fixture_maps_snapshot(page,mapping,key,now):
    """Full 15-card synthetic rendered fixture; contract stays #577.
    Real provider card container/complete count selectors remain unverified.
    """
    if not page.url.startswith("about:blank"):raise DriverError("fixture_only")
    c.manifest_keys(mapping)
    today=now.astimezone(c.MOSCOW).date();lo=today-timedelta(days=2)
    points=[]
    for restaurant,card in mapping.items():
        area=_one(page.get_by_role("region",name="Ресторан "+restaurant,exact=True))
        _label(area,"Карточка "+card)
        _label(area,"Показаны все записи")
        if _visible(area.get_by_text("Посмотреть ещё",exact=True)):raise DriverError("pagination_incomplete")
        n=int(re.search(r"\d+",_visible_text(_one(area.get_by_text(re.compile(r"^Всего \d{1,4} отзывов$"))))).group())
        articles=_visible(area.get_by_role("article"))
        if n>c.MAX_ROWS or len(articles)!=n:raise DriverError("coverage_unverified")
        rows=[]
        for article in articles:
            # The fixture contains no guest text or name, only visible
            # business rating/date and Share link. Raw link read in memory.
            date_text=_visible_text(_one(article.get_by_text(re.compile(r"^Дата: \d{4}-\d{2}-\d{2}$"))))
            rating_text=_visible_text(_one(article.get_by_text(re.compile(r"^Оценка: [1-5]/5$"))))
            link=_one(article.get_by_role("link",name="Telegram",exact=True))
            href=link.get_attribute("href")
            if type(href) is not str:raise DriverError("review_share_unverified")
            c.maps_public_review_id(href,card)
            rows.append({"visible_share_href":href,"source_date":date_text[6:],"rating":int(rating_text[8]),"issue":"details"})
        points.append({"restaurant_key":restaurant,"source_key":card,"complete":True,"pagination_complete":True,
                       "expected_count":n,"rows":rows,"days":[],"observed_at":now.isoformat()})
    return c.visible_maps_payload(mapping,{"source":"maps","interface":"authorized_visible_ui","complete":True,
        "observed_at":now.isoformat(),"from_date":lo.isoformat(),"through_date":today.isoformat(),
        "all_ratings":True,"service":"maps","service_filter_confirmed":True,
        "points":points},now,key)
