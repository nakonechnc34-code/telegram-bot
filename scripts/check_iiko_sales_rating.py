"""Read-only inventory of relevant iiko metadata. Does not run SALES reports."""
from __future__ import annotations

import json
import re
import sys

from scripts import check_iiko_sales_access as access
from utils.sales_product_rating import catalogue_query, compact_catalogue_page

_PRODUCT_PATH = "/api/nomenclature/v2/product/list"
_FIELD = re.compile(r"[A-Za-z][A-Za-z0-9._]{0,80}\Z")
_HINT = re.compile(
    r"dish|product|modifier|order.?type|order.?source|origin|cash|amount|unit|quantity|return|"
    r"товар|блюд|модификатор|источник заказа|тип заказа|касс|единиц|количеств|возврат",
    re.I,
)


def _catalogue_sample(opener, token):
    index = next(i for i, (path, _) in enumerate(access.CHECKS) if path == _PRODUCT_PATH)
    raw = access.iiko_request(opener, index, catalogue_query(limit=1),
                              token, timeout=access.MANUAL_METADATA_TIMEOUT)
    page = compact_catalogue_page(raw, limit=1, offset=0)
    if bool(page["items"]) != bool(page["total"]):
        raise ValueError("Неполная первая страница каталога.")
    return page


def check_catalogue(values):
    """Check only read access to a sample; never return product names or credentials."""
    with access.manual_session() as opener:
        token = access.report_token(access.iiko_request(opener, 0, values, timeout=8))
        try:
            page = _catalogue_sample(opener, token)
        except access.ProbeHTTPError as error:
            if error.status in (401, 403):
                return {"outcome": "catalogue_denied", "upstream_status": error.status}
            raise
        except ValueError:
            return {"outcome": "invalid_catalogue"}
        return {"outcome": "available" if page["items"] else "empty", "total": page["total"]}


def diagnostic(values):
    with access.manual_session() as opener:
        token = access.report_token(access.iiko_request(opener, 0, values, timeout=8))
        status = {}
        try:
            cols = access.sales_report_columns(opener, token, timeout=access.MANUAL_METADATA_TIMEOUT)
        except access.ProbeError as error:
            status["sales_columns"] = {"ok": False, "http_status": getattr(error, "status", None)}
        else:
            matched = []
            for col in cols:
                name, label = col.get("name"), col.get("displayName")
                if (not isinstance(name, str) or not _FIELD.fullmatch(name)
                        or not isinstance(label, str) or not label.isprintable()
                        or not _HINT.search(name + " " + label)):
                    continue
                matched.append({
                    "name": name, "label": label[:120],
                    "group": col.get("canGroup") is True,
                    "filter": col.get("canFilter") is True,
                    "aggregate": col.get("canAggregate") is True,
                })
            status["sales_columns"] = {"ok": True, "fields": matched[:120], "truncated": len(matched) > 120}
        try:
            page = _catalogue_sample(opener, token)
        except access.ProbeError as error:
            status["catalogue"] = {"ok": False, "http_status": getattr(error, "status", None)}
        except ValueError:
            status["catalogue"] = {"ok": False, "format_valid": False}
        else:
            status["catalogue"] = {"ok": True, "sample_available": bool(page["items"])}
    return status


def main():
    try:
        result = diagnostic(access.credentials(interactive=False))
    except access.ProbeError as error:
        print(json.dumps({"ok": False, "stage": "auth_or_configuration",
                          "http_status": getattr(error, "status", None)}, ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if all(probe["ok"] for probe in result.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
