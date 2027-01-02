#!/usr/bin/env python3
"""Build a private WOKKER/iiko map from three reviewed local UTF-8 CSV files."""
import argparse
from collections import Counter, defaultdict
import csv
from datetime import date
import json
from pathlib import Path
import re
import sys
from uuid import UUID

HEADS = {
    "wokker": ("wokker_user_id", "restaurant_key", "personnel_number"),
    "iiko": ("organization_id", "iiko_employee_id", "personnel_number", "is_fired"),
    "restaurants": ("restaurant_key", "organization_id", "attendance_type_ids"),
}
ANCHOR_HEADERS = ("personnel_number", "anchor_status")


def read_csv(path, kind):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        expected = ANCHOR_HEADERS if kind == "anchors" else HEADS[kind]
        if tuple(next(reader, ())) != expected:
            raise ValueError(f"{kind}: неожидаемые колонки")
        result = []
        for row in reader:
            if len(row) != len(expected) or len(result) >= 5000:
                raise ValueError(f"{kind}: некорректная или слишком большая таблица")
            result.append(tuple(field.strip() for field in row))
        return result


def code(value):
    # Plain text, with the original leading zeros. Never interpret as a number.
    if not value or len(value) > 50 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Некорректный табельный номер")
    return value


def site(value):
    if not value or len(value) > 200 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError("Некорректный ключ точки")
    return value


def uid(value):
    try:
        out = UUID(value)
    except ValueError:
        raise ValueError("Некорректный UUID") from None
    if not out.int or str(out) != value.lower():
        raise ValueError("Некорректный UUID")
    return str(out)


def wokker_id(value):
    if not re.fullmatch(r"[1-9][0-9]{0,18}", value) or int(value) >= 1 << 63:
        raise ValueError("Некорректный Wokker ID")
    return int(value)


def window(start, end):
    try:
        first, last = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError:
        raise ValueError("Формат периода: YYYY-MM-DD") from None
    if first.isoformat() != start or last.isoformat() != end or not 0 <= (last - first).days < 90:
        raise ValueError("Период должен быть не длиннее 90 календарных дней")


def build(wokker, iiko, locations, start, end, anchors=(), *, explain=False):
    window(start, end)
    if not 1 <= len(locations) <= 50:
        raise ValueError("Таблица точек: от 1 до 50 строк")
    links, orgs = {}, {}
    for location, organization, worktypes in locations:
        location, organization = site(location), uid(organization)
        types = tuple(uid(value.strip()) for value in worktypes.split(";"))
        if location in links or organization in orgs or not 1 <= len(types) <= 8 or len(set(types)) != len(types):
            raise ValueError("Неоднозначная точка, организация или тип явки")
        links[location] = organization, types
        orgs[organization] = location
    stats = Counter()
    wrows, irows = defaultdict(list), defaultdict(list)
    wseen, iseen, wcodes, icodes = Counter(), Counter(), Counter(), Counter()
    anchor_status = defaultdict(list)
    active_orgs_by_code = defaultdict(list)
    for number, status in anchors:
        if status not in {"absent", "present", "ambiguous", "unverified"}:
            raise ValueError("Некорректный статус проверки учётной записи")
        anchor_status[code(number)].append(status)
    for internal, location, number in wokker:
        internal, location = wokker_id(internal), site(location)
        wseen[internal] += 1
        if number:
            wcodes[code(number)] += 1
        if not number or location not in links:
            stats["wokker_outside_or_missing"] += 1
            continue
        wrows[location, code(number)].append(internal)
    for organization, employee, number, is_fired in iiko:
        organization, employee = uid(organization), uid(employee)
        if is_fired not in {"true", "false", ""}:
            raise ValueError("Некорректный флаг iiko isFired")
        iseen[employee] += 1
        if number:
            icodes[code(number)] += 1
            if explain and is_fired == "false":
                active_orgs_by_code[number].append((organization, employee))
        if not number or organization not in orgs or is_fired != "false":
            stats["iiko_ineligible_outside_or_missing"] += 1
            continue
        irows[orgs[organization], code(number)].append(employee)
    matched, review = defaultdict(list), []
    for pair in sorted(wrows.keys() | irows.keys()):
        left, right = wrows.get(pair, []), irows.get(pair, [])
        if (len(left) > 1 or len(right) > 1
                or any(wseen[key] != 1 for key in left) or any(iseen[key] != 1 for key in right)):
            stats["duplicate_groups_excluded"] += 1
            if explain:
                stats["wokker_ambiguous_rows"] += len(left)
        elif not left or not right:
            stats["unmatched_attendance_groups_excluded"] += 1
            if explain and left:
                number = pair[1]
                remote = active_orgs_by_code.get(number, [])
                if not icodes[number]:
                    reason = "wokker_unmatched_code_not_in_export"
                elif (wcodes[number] == 1 and icodes[number] == 1 and len(remote) == 1
                        and iseen[remote[0][1]] == 1 and remote[0][0] != links[pair[0]][0]
                        and remote[0][0] in orgs):
                    reason = "wokker_unmatched_unique_other_organization"
                else:
                    reason = "wokker_unmatched_unproven"
                stats[reason] += len(left)
            if right:
                number = pair[1]
                status = anchor_status.get(number, [])
                if icodes[number] != 1 or len(status) > 1 or status == ["ambiguous"] or wcodes[number] > 1:
                    stats["onboarding_ambiguous"] += 1
                elif wcodes[number] or status == ["present"]:
                    stats["onboarding_conflict_existing_anchor"] += 1
                elif status != ["absent"]:
                    stats["onboarding_unverified"] += 1
                else:
                    # Not an account or approval. This only records the evidence
                    # needed for an independently reviewed onboarding draft.
                    review.append({"source_employee_id":right[0],"source_organization_id":links[pair[0]][0],
                                   "restaurant_key":pair[0],"reconciliation_result":"missing"})
                    stats["onboarding_confirmed_missing"] += 1
        else:
            matched[pair[0]].append({"wokker_user_id":left[0],"iiko_employee_id":right[0]})
            stats["matched_employees"] += 1
    items = []
    for location, employees in sorted(matched.items()):
        if len(employees) > 100:
            raise ValueError("Более 100 совпадений в одной точке: карта не создана")
        organization, types = links[location]
        items.append({"restaurant_key":location,"organization_id":organization,
                      "attendance_type_ids":list(types),"employees":sorted(employees,key=lambda row:row["wokker_user_id"])})
    stats["mapped_restaurants"] = len(items)
    stats["restaurants_without_matches"] = len(links) - len(items)
    if explain:
        # Count input Wokker rows, not distinct iiko employees, groups or arrivals.
        # These are observations of the supplied export, never proof of live absence.
        categories = ("matched_employees", "wokker_outside_or_missing", "wokker_ambiguous_rows",
                      "wokker_unmatched_code_not_in_export", "wokker_unmatched_unique_other_organization",
                      "wokker_unmatched_unproven")
        for reason in categories:
            stats.setdefault(reason, 0)
        stats["wokker_export_rows"] = len(wokker)
        if sum(stats[key] for key in categories) != len(wokker):
            raise ValueError("Не удалось сверить количество строк Wokker")
    return {"version":1,"source":"iiko_cloud_attendance","valid_from":start,"valid_until":end,"restaurants":items}, stats, review


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in HEADS:
        parser.add_argument("--"+key, required=True, type=Path)
    parser.add_argument("--valid-from", required=True)
    parser.add_argument("--valid-until", required=True)
    output = parser.add_mutually_exclusive_group(required=True)
    output.add_argument("--out", type=Path)
    output.add_argument("--report-only", action="store_true", help="только причины и количество строк; не создавать карту")
    parser.add_argument("--anchors", type=Path, help="опциональная отдельная глобальная проверка учётных записей")
    args = parser.parse_args()
    try:
        result, stats, _review = build(
            *(read_csv(getattr(args, key), key) for key in HEADS), args.valid_from, args.valid_until,
            read_csv(args.anchors, "anchors") if args.anchors else (), explain=args.report_only,
        )
        # Only known aggregate counters may appear in an operator report.
        fields = (
            "wokker_outside_or_missing", "iiko_ineligible_outside_or_missing",
            "duplicate_groups_excluded", "wokker_ambiguous_rows", "unmatched_attendance_groups_excluded",
            "wokker_unmatched_code_not_in_export", "wokker_unmatched_unique_other_organization",
            "wokker_unmatched_unproven", "onboarding_ambiguous", "onboarding_conflict_existing_anchor",
            "onboarding_unverified", "onboarding_confirmed_missing", "matched_employees",
            "mapped_restaurants", "restaurants_without_matches", "wokker_export_rows",
        )
        counts = {field: int(stats[field]) for field in fields if field in stats}
        print(json.dumps(counts, ensure_ascii=False, sort_keys=True))
        if args.report_only:
            return 0
        if not result["restaurants"]:
            raise ValueError("Нет однозначно подтверждённых совпадений, карта не создана")
        payload = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        if len(payload) > 512 * 1024:
            raise ValueError("Карта превышает разрешённый размер")
        # Never overwrite any existing file.
        with args.out.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(payload + "\n")
    except ValueError as exc:
        # Own fixed messages only; malformed input never appears in logs.
        safe = str(exc) if type(exc) is ValueError and not isinstance(exc, UnicodeError) else "Некорректная кодировка CSV"
        print(f"Ошибка: {safe}", file=sys.stderr)
        return 2
    except (OSError, csv.Error):
        print("Ошибка чтения CSV или создания нового файла: проверьте пути и что выходного файла ещё нет.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
