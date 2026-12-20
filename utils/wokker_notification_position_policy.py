"""Draft notification policy: only position-scoped vetoes, never grants."""
from utils.wokker_notification_contract import Kind

KINDS = (
    (Kind.NEWS_PUBLISHED.value, "Общесетевые новости", "Рассылка Android работает независимо от черновика"),
    (Kind.ORDER_SUBMITTED.value, "Заказы", "Штатная рассылка ещё не подключена"),
    (Kind.SCHEDULE_PUBLISHED.value, "Расписание", "Штатная рассылка ещё не подключена"),
    (Kind.MEDBOOK_EXPIRED.value, "Медкнижки", "Штатная рассылка ещё не подключена"),
)
NEWS, ORDER, SCHEDULE, MEDBOOK = (kind for kind, _, _ in KINDS)
# Distinct positions, not broad authorization roles. Aliases correspond to the same job.
POSITIONS = {
    "employee": ("Сотрудник", (), (NEWS,)),
    "cook": ("Повар", (), (NEWS,)),
    "cold_shop": ("Холодный цех", ("Повар холодного цеха",), (NEWS, SCHEDULE)),
    "hot_shop": ("Горячий цех", ("Повар горячего цеха",), (NEWS, SCHEDULE)),
    "shift_manager": ("Управляющий смены", ("Управляющий сменой",), (NEWS, SCHEDULE)),
    "territory_manager": ("Территориальный управляющий", (), (NEWS, ORDER)),
    "hr": ("HR", ("HR-специалист", "HR специалист"), (NEWS, MEDBOOK)),
    "project_manager": ("Руководитель проекта", (), (NEWS,)),
    "superadmin": ("Суперадмин", (), (NEWS,)),
}
_CELLS = frozenset((position, kind) for position, (_, _, kinds) in POSITIONS.items() for kind in kinds)


def _normalize(value):
    return " ".join(value.casefold().split()).replace("‑", "-").replace("–", "-") if isinstance(value, str) else ""


_NAMES = {_normalize(name): key for key, (title, aliases, _) in POSITIONS.items() for name in (title, *aliases)}


def position_key(value):
    # Never substitute account permissions, user ID, or a broad 'other' role.
    return _NAMES.get(_normalize(value))


def draft_can_only_narrow(position, kind, already_authorized, denied_pairs):
    """Pure contract for future integrations; do not call from a live route yet."""
    cell = (position_key(position), kind)
    return already_authorized is True and cell in _CELLS and cell not in denied_pairs


def validate_denials(value):
    if not isinstance(value, list) or len(value) > len(_CELLS):
        raise ValueError("invalid_matrix")
    denied = set()
    for item in value:
        if (not isinstance(item, dict) or set(item) != {"position", "kind"}
                or type(item["position"]) is not str or type(item["kind"]) is not str):
            raise ValueError("invalid_matrix")
        pair = (item["position"], item["kind"])
        if pair not in _CELLS or pair in denied:
            raise ValueError("invalid_matrix")
        denied.add(pair)
    return tuple(sorted(denied))


def denial_payload(pairs):
    return [{"position": p, "kind": k} for p, k in pairs]


def matrix_document(revision, denied, *, news_policy_active=False):
    return {
        "draft": not news_policy_active, "news_policy_active": news_policy_active,
        "revision": revision, "denied": denial_payload(denied),
        "kinds": [{"key":k, "label":title, "status":"Действует для Android" if k == NEWS and news_policy_active else state}
                  for k, title, state in KINDS],
        "positions": [{"key": p, "label": title, "aliases": list(aliases), "kinds": list(kinds)}
                      for p, (title, aliases, kinds) in POSITIONS.items()],
    }
