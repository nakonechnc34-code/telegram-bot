"""Export existing synthetic UI fixtures; no server or network is started."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from emulator_fixture import Fixture


class Snapshot(Fixture):
    enabled = True
    token = "synthetic-preview"
    territorial_design = True

    def send(self, code, payload):
        if code != 200:
            raise RuntimeError(f"Unexpected fixture status: {code}")
        self.payload = payload


request = object.__new__(Snapshot)
request.headers = {"Authorization": "Bearer " + request.token}
routes = {
    "WORKSPACE": "workspace", "HOME_NEWS": "home/news", "HOME_DIRECTORY": "home/restaurants",
    "RESTAURANTS": "sales/restaurants", "OVERVIEW": "sales/overview", "PLANS": "sales/plans",
    "RATING": "sales/rating", "ORDERS_OWNER_QUEUE": "orders/owner_queue", "TEAM": "team",
}
day = datetime.now(ZoneInfo("Europe/Moscow")).date()
data = {}
for route, command in routes.items():
    request.report(command, {"offset": 0} if route == "ORDERS_OWNER_QUEUE" else {
        "period": "1d", "date_from": day.isoformat(),
    })
    data[route] = request.payload

data["WORKSPACE"]["name"] = "Алексей К. · демо"
data["HOME_NEWS"]["item"]["title"] = "Новости · пример записи"
for row in data["ORDERS_OWNER_QUEUE"]["data"]["orders"]:
    row["date"] = "__PREVIEW_YESTERDAY__" if row["status"] == "shared" else "__PREVIEW_TODAY__"
data["CONTROL_LIST"] = {"checks": [{
    "id": "1", "restaurant": "Северный", "title": "Демо-проверка", "score": 93,
    "completed_at": "__PREVIEW_YESTERDAY__T12:00:00+03:00",
}], "more": False}
data["CONTROL_REPORT"] = {"check": data["CONTROL_LIST"]["checks"][0], "sections": [{
    "title": "Стандарты обслуживания", "earned": 14, "possible": 15, "passed": 14, "failed": 1,
}]}

encoded = json.dumps(data, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
for days, replacement in ((0, "__PREVIEW_TODAY__"), (1, "__PREVIEW_YESTERDAY__"), (7, "__PREVIEW_PRIOR__")):
    encoded = encoded.replace((day - timedelta(days=days)).isoformat(), replacement)
Path(sys.argv[1]).write_text(encoded + "\n", encoding="utf-8")
