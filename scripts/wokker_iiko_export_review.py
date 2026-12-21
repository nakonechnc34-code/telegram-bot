#!/usr/bin/env python3
"""Read only scoped iikoCloud metadata for local WOKKER reconciliation (Python 3.10+)."""
import argparse
from collections import Counter
import csv
from datetime import datetime, timedelta, timezone
from getpass import getpass, GetPassWarning
import json
from pathlib import Path
import tempfile
import sys
from urllib.request import build_opener, HTTPRedirectHandler, Request
import warnings
import os

if __package__:
    from .wokker_iiko_verify_restaurants import match_name, read_rows, restaurant_code
    from .wokker_iiko_map import site, uid, code
else:
    from wokker_iiko_verify_restaurants import match_name, read_rows, restaurant_code
    from wokker_iiko_map import site, uid, code

HOST = "https://api-ru.iiko.services"
TOKEN, ORGS = "/api/v2/access_token", "/api/1/organizations"
EMP = "/api/employees/v1/employee/list"
TYPES = "/api/employees/v1/attendance-type/list"
PUBLIC_PATHS = {TOKEN, ORGS, EMP, TYPES}
LIMIT, MAX_EMP, MAX_TYPES = 100, 5000, 1000
MOSCOW = timezone(timedelta(hours=3))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(opener, path, body, token=None):
    if path not in PUBLIC_PATHS:
        raise ValueError("Unexpected endpoint")
    headers = {"Content-Type":"application/json","Accept":"application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(HOST + path, data=json.dumps(body).encode(), headers=headers, method="POST")
    try:
        with opener.open(req, timeout=20) as res:
            data = res.read(1024 * 1024 + 1)
    except Exception:
        raise ValueError("Read failed at " + path) from None
    if len(data) > 1024 * 1024:
        raise ValueError("Response exceeds the size boundary")
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise ValueError("Invalid response at " + path) from None


def complete_pages(fetch, path, body, max_items):
    seen, offset, expected = set(), 0, None
    while True:
        reply = fetch(path, {**body,"limit":LIMIT,"offset":offset})
        if type(reply) is not dict:
            raise ValueError("Invalid paginated response")
        items, n, got, limit = (reply.get(k) for k in ("items","totalCount","offset","limit"))
        if (type(items) is not list or type(n) is not int or not 0 <= n <= max_items
                or type(got) is not int or got != offset or not 0 <= offset <= n or type(limit) is not int
                or not 1 <= limit <= LIMIT or len(items) != min(limit, n - offset)
                or expected is not None and n != expected):
            raise ValueError("Incomplete or inconsistent pagination at " + path)
        expected = n
        for item in items:
            if type(item) is not dict or type(item.get("id")) is not str:
                raise ValueError("Missing record identity")
            ident = uid(item["id"])
            if ident in seen:
                raise ValueError("Repeated record identity")
            seen.add(ident)
            yield ident, item
        offset += len(items)
        if offset == n:
            break


def collect(fetch, points):
    if not 1 <= len(points) <= 50:
        raise ValueError("Invalid WOKKER scope")
    wanted = [(site(key),restaurant_code(num),match_name(name)) for key,num,name in points]
    if len({x[0] for x in wanted}) != len(wanted) or len({x[1] for x in wanted}) != len(wanted):
        raise ValueError("Duplicate WOKKER point")
    if any(key.strip().casefold() in {"office","офис"} for key,_,_ in wanted):
        raise ValueError("Office is out of scope")
    result = fetch(ORGS, {"includeDisabled":False,"returnAdditionalInfo":False})
    organizations = result.get("organizations") if type(result) is dict else None
    if type(organizations) is not list or not 1 <= len(organizations) <= 1000:
        raise ValueError("Invalid organization list")
    catalog, list_codes = {}, Counter()
    for item in organizations:
        if type(item) is not dict or type(item.get("id")) is not str:
            raise ValueError("Missing organization identity")
        ident = uid(item["id"])
        name, num = item.get("name"), item.get("code")
        if ident in catalog:
            raise ValueError("Duplicate Cloud organization")
        if num is not None and type(num) is not str or name is not None and type(name) is not str:
            raise ValueError("Invalid organization metadata")
        num = (num or "").strip()
        catalog[ident] = (name or "", num)
        list_codes[num] += 1
    point_names = {x[2] for x in wanted}
    point_codes = {x[1] for x in wanted}
    selected_catalog = [(ident,name,num) for ident,(name,num) in catalog.items()
                        if name.strip() and (match_name(name) in point_names or num in point_codes)]
    exact, unresolved = [], []
    for key, num, name in wanted:
        matches = [(ident,label) for ident,label,n in selected_catalog if n == num and match_name(label) == name]
        if len(matches) == 1 and list_codes[num] == 1:
            exact.append((key,num,matches[0][0]))
        else:
            unresolved.append((key,num))
    if not exact:
        return selected_catalog, exact, unresolved, [], []
    types = []
    for type_id, item in complete_pages(fetch, TYPES, {"isDeleted":False}, MAX_TYPES):
        if type(item.get("isPresence")) is not bool or item.get("isDeleted") is not False:
            raise ValueError("Unsupported attendance type response")
        if item["isPresence"]:
            types.append((type_id, site(item["name"]), site(item["code"])))
    if not types:
        raise ValueError("No documented presence types")
    employees = []
    seen = set()
    for _, _, org_id in exact:
        body = {"filters":[{"field":"mainOrganizationId","value":org_id}],
                "fields":["id","mainOrganizationId","code","isFired"]}
        for employee_id, row in complete_pages(fetch, EMP, body, MAX_EMP):
            org, number, is_fired = row.get("mainOrganizationId"),row.get("code"),row.get("isFired")
            if (type(org) is not str or uid(org) != org_id or type(is_fired) is not bool
                    or number is not None and type(number) is not str or employee_id in seen):
                raise ValueError("Employee scope or identity conflict")
            seen.add(employee_id)
            if len(seen) > MAX_EMP:
                raise ValueError("Employee export exceeds approved boundary")
            if not is_fired and number and number.strip():
                employees.append((org_id,employee_id,code(number.strip()),"false"))
    return selected_catalog, exact, unresolved, types, employees


def write_csv(folder, filename, headers, rows):
    with (folder / filename).open("x", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restaurants", type=Path, required=True)
    args = parser.parse_args()
    try:
        if not sys.stdin.isatty() or not sys.stderr.isatty():
            raise ValueError("Interactive console required")
        root = os.getenv("LOCALAPPDATA")
        if not root or not Path(root).is_dir():
            raise ValueError("Windows local profile required")
        points = read_rows(args.restaurants, "restaurants")
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            credentials = {k:getpass(prompt) for k,prompt in (
                ("appId","Wokker Расписание App ID: "),
                ("clientSecret","Wokker Расписание Client Secret: "),
                ("apiKey","Разрешённый iiko API key: "))}
        if any(not value or len(value) > 4096 for value in credentials.values()):
            raise ValueError("Invalid credentials format")
        opener = build_opener(NoRedirect())
        auth = request(opener,TOKEN,credentials)
        credentials.clear()
        token = auth.get("token") if type(auth) is dict else None
        del auth
        if not isinstance(token,str) or not token or len(token)>10000:
            raise ValueError("No authorization token")
        collected = collect(lambda p,b:request(opener,p,b,token),points)
        del token
        catalog, exact, unresolved, types, employees = collected
        now = datetime.now(MOSCOW)
        out = Path(tempfile.mkdtemp(prefix="Wokker-iiko-review-",dir=root))
        write_csv(out,"iiko-organizations.csv",("organization_id","name"),((a,b) for a,b,_ in catalog))
        write_csv(out,"iiko-code-candidates.csv",("restaurant_key","iiko_code","organization_id"),exact)
        write_csv(out,"unresolved.csv",("restaurant_key","iiko_code"),unresolved)
        write_csv(out,"iiko-presence-type-candidates.csv",("attendance_type_id","name","code"),types)
        write_csv(out,"iiko-employees.csv",("organization_id","iiko_employee_id","personnel_number","is_fired"),employees)
        # Written last: only this marker denotes a full successful local export.
        with (out / "complete.json").open("x",encoding="utf-8") as stream:
            json.dump({"exported_at":now.isoformat(),"moscow_date":now.date().isoformat(),
                       "verified_pairs_pending_review":len(exact),"unresolved":len(unresolved),
                       "employee_metadata_rows":len(employees),"presence_type_candidates":len(types)},stream)
        print(f"Готово: точных кандидатов {len(exact)}, требуют проверки {len(unresolved)}. Папка: {out}")
    except (OSError, ValueError, UnicodeError, csv.Error, GetPassWarning, KeyboardInterrupt, KeyError, TypeError):
        print("Экспорт не завершён: проверьте доступ, формат входного файла и ответ API. Не используйте папку без complete.json.")
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
