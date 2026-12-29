"""Pure stop-list message previews. No provider, network or dispatch."""
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo
from utils.iiko_stoplists_source import ProductLabel, Transition

MOSCOW = ZoneInfo("Europe/Moscow")


class PreviewError(ValueError):
    """Fixed diagnostic codes; never includes input or secrets."""


def clean(value):
    if (type(value) is not str or not value.strip() or len(value)>200
            or not all(c.isprintable() for c in value)):
        raise PreviewError("invalid_label")
    return value.strip()


def time_msk(value):
    if not isinstance(value,datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise PreviewError("invalid_time")
    return value.astimezone(MOSCOW)


def item_text(label):
    if type(label) is not ProductLabel or not label.valid():
        raise PreviewError("invalid_item")
    prefix="Доп. " if label.kind=="modifier" and not label.name.startswith("Доп. ") else ""
    return prefix+clean(label.name)+(", "+clean(label.size) if label.size is not None else "")


def _bullets(labels):
    return ["• "+item_text(label) for label in labels]


def _bounded(lines):
    # This layer previews one message. Overlong reports require an explicit
    # future batch policy at transport; never silently truncate positions.
    body="\n".join(lines)
    if len(body.encode("utf-16-le"))//2>4096:
        raise PreviewError("preview_requires_batch")
    return body


def event_preview(transitions,restaurant_name):
    if type(transitions) is not tuple or not transitions or any(type(t) is not Transition for t in transitions):
        raise PreviewError("invalid_transition")
    first=transitions[0]
    def direction(t):
        if t.before in ("AVAILABLE","LIMITED") and t.after=="STOP":
            return "placed"
        if t.before=="STOP" and t.after in ("AVAILABLE","LIMITED"):
            return "removed"
        raise PreviewError("not_stop_transition")
    kind=direction(first)
    seen=set()
    for t in transitions:
        if (t.restaurant_key!=first.restaurant_key or t.scope!=first.scope
            or t.observed_at!=first.observed_at or direction(t)!=kind or t.identity in seen):
            raise PreviewError("mixed_or_duplicate_transition")
        seen.add(t.identity)
    title="🔴 Поставлено на стоп" if kind=="placed" else "🟢 Снято со стопа"
    return _bounded([title,"Ресторан: "+clean(restaurant_name),
                     "Время: "+time_msk(first.observed_at).strftime("%H:%M"),"",
                     *_bullets([t.label for t in transitions])])


@dataclass(frozen=True)
class SummaryPoint:
    key: str
    # None is incomplete / stale / unknown, NOT an empty complete list.
    verified_items: tuple[ProductLabel,...] | None


def summary_preview(selected,points,observed_at):
    # selected is exactly the ordered key->name mapping for one planned route.
    # Caller must qualify every terminal group before producing verified_items.
    if type(selected) is not dict or not selected or len(selected)>500 or type(points) is not tuple:
        raise PreviewError("invalid_route")
    indexed={}
    for point in points:
        if (type(point) is not SummaryPoint or point.key not in selected or point.key in indexed
            or (point.verified_items is not None and type(point.verified_items) is not tuple)):
            raise PreviewError("invalid_point")
        indexed[point.key]=point.verified_items
    stamp=time_msk(observed_at)
    lines=["Стоп-листы","Дата: "+stamp.strftime("%d.%m.%Y"),"Время: "+stamp.strftime("%H:%M")]
    empty=[];unknown=[]
    for key,name in selected.items():
        name=clean(name)
        items=indexed.get(key)
        if items is None:
            unknown.append(name)
        elif not items:
            empty.append(name)
        else:
            lines.extend(["",name,*_bullets(items)])
    if empty:
        lines.extend(["","Без стопов:",*empty])
    if unknown:
        lines.extend(["","⚠️ Свежесть не подтверждена:",*unknown])
    return _bounded(lines)
