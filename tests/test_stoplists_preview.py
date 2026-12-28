from datetime import datetime,timezone
from decimal import Decimal
import pytest
from utils.iiko_stoplists_source import Scope,ItemKey,ProductLabel,Transition
from utils.stoplists_preview import PreviewError, SummaryPoint,event_preview,summary_preview

STAMP=datetime(2026,12,29,11,32,tzinfo=timezone.utc)
SCOPE=Scope("11111111-1111-1111-1111-111111111111","22222222-2222-2222-2222-222222222222")
DISH=ProductLabel("Вок с курицей")
ADDON=ProductLabel("курица",kind="modifier")

def transition(label,before,after,product):
    return Transition(SCOPE,"city",ItemKey(product),label,before,after,Decimal("0") if after=="STOP" else None,None,STAMP,1)

def pair(before,after):
    return (transition(DISH,before,after,"33333333-3333-3333-3333-333333333333"),
            transition(ADDON,before,after,"44444444-4444-4444-4444-444444444444"))

@pytest.mark.parametrize("before,after,title",[
 ("AVAILABLE","STOP","🔴 Поставлено на стоп"),("STOP","AVAILABLE","🟢 Снято со стопа"),
 ("LIMITED","STOP","🔴 Поставлено на стоп"),("STOP","LIMITED","🟢 Снято со стопа")])
def test_exact_event_preview(before,after,title):
    assert event_preview(pair(before,after),"Москва-Сити")==title+"\nРесторан: Москва-Сити\nВремя: 14:32\n\n• Вок с курицей\n• Доп. курица"

def test_no_fake_transition_or_duplicate_or_injected_label():
    first=pair("AVAILABLE","STOP")[0]
    with pytest.raises(PreviewError): event_preview((first,first),"Москва-Сити")
    with pytest.raises(PreviewError): event_preview(pair("AVAILABLE","LIMITED"),"Москва-Сити")
    with pytest.raises(PreviewError): event_preview((first,),"a\nforged")
    with pytest.raises(PreviewError): event_preview((first,pair("STOP","AVAILABLE")[1]),"Москва-Сити")

def test_summary_one_message_fresh_empty_stale_and_missing_separate():
    text=summary_preview({"city":"Москва-Сити","fresh":"Океания","stale":"Ереван","missing":"ЦДМ"},
        (SummaryPoint("city",(DISH,ADDON)),SummaryPoint("fresh",()),SummaryPoint("stale",None)),STAMP)
    assert text=="Стоп-листы\nДата: 29.12.2026\nВремя: 14:32\n\nМосква-Сити\n• Вок с курицей\n• Доп. курица\n\nБез стопов:\nОкеания\n\n⚠️ Свежесть не подтверждена:\nЕреван\nЦДМ"

def test_summary_does_not_accept_other_route_or_duplicate_points():
    for points in [(SummaryPoint("outside",()),),(SummaryPoint("city",()),SummaryPoint("city",None))]:
        with pytest.raises(PreviewError): summary_preview({"city":"Москва-Сити"},points,STAMP)

def test_overlong_preview_requires_future_batch_no_truncation():
    with pytest.raises(PreviewError,match="preview_requires_batch"):
        summary_preview({"city":"Москва-Сити"},(SummaryPoint("city",tuple(ProductLabel("а"*200) for _ in range(25))),),STAMP)
