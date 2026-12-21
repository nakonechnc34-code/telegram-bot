#!/usr/bin/env python3
"""Offline review of WOKKER restaurant codes against iikoCloud organization IDs."""
import argparse
from collections import Counter, defaultdict
import csv
import json
from pathlib import Path
import re
import sys
import unicodedata

try:
    from .wokker_iiko_map import site, uid
except ImportError:  # Python CLI invocation from the scripts directory.
    from wokker_iiko_map import site, uid

HEADS = {
    "restaurants": ("restaurant_key", "iiko_code", "iiko_name"),
    "organizations": ("organization_id", "name"),
    "verified": ("restaurant_key", "iiko_code", "organization_id", "attendance_type_ids"),
}
MAX_ROWS = 1000


def read_rows(path, kind):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        parsed = csv.reader(stream, strict=True)
        headers = HEADS[kind]
        if tuple(next(parsed, ())) != headers:
            raise ValueError("Неподходящий набор колонок")
        rows = []
        for row in parsed:
            if len(row) != len(headers) or len(rows) >= MAX_ROWS:
                raise ValueError("Некорректная или слишком большая таблица")
            rows.append(tuple(value.strip() for value in row))
        return rows


def match_name(value):
    clean = site(value)
    return " ".join(unicodedata.normalize("NFC", clean).casefold().split())


def restaurant_code(value):
    if not re.fullmatch(r"[0-9]{1,30}", value):
        raise ValueError("Номер точки должен быть последовательностью цифр")
    return value


def tree_rows(tree):
    """Use only the explicit Cloud organizationId on a DEPARTMENT with code."""
    if type(tree) is not list:
        raise ValueError("Ожидался массив организаций iiko")
    stack, count, rows = list(tree), 0, []
    while stack:
        node = stack.pop()
        count += 1
        if type(node) is not dict or count > MAX_ROWS:
            raise ValueError("Некорректное или слишком большое дерево iiko")
        children = node.get("children", [])
        if type(children) is not list or count + len(stack) + len(children) > MAX_ROWS:
            raise ValueError("Некорректные дочерние организации iiko")
        stack.extend(children)
        code, org, name = (node.get(field) for field in ("code", "organizationId", "name"))
        if (node.get("type") == "DEPARTMENT" and type(code) is str
                and re.fullmatch(r"[0-9]{1,30}", code) and type(org) is str and type(name) is str):
            # Neither iikoUid (RMS) nor list position is a cloud ID.
            rows.append((code, org, name))
    return rows


def proposal(restaurants, organizations, reviewed=(), tree_evidence=()):
    if not 1 <= len(restaurants) <= 50 or not 1 <= len(organizations) <= MAX_ROWS:
        raise ValueError("Нужно от 1 до 50 точек WOKKER и список организаций iiko")
    wokker = {}
    code_counts, name_counts = Counter(), Counter()
    for key, code, name in restaurants:
        key, code, name = site(key), restaurant_code(code), match_name(name)
        if key in wokker:
            raise ValueError("Повтор ключа точки WOKKER")
        wokker[key] = (code, name)
        code_counts[code] += 1
        name_counts[name] += 1
    cloud, names = {}, defaultdict(list)
    for organization, label in organizations:
        organization, name = uid(organization), match_name(label)
        if organization in cloud:
            raise ValueError("Повтор UUID компании iiko")
        cloud[organization] = label
        names[name].append(organization)

    evidence, evidence_ids = defaultdict(list), Counter()
    for code, organization, name in tree_evidence:
        code, organization, name = restaurant_code(code), uid(organization), match_name(name)
        evidence[code].append((organization, name))
        evidence_ids[organization] += 1

    verified, used = {}, set()
    for key, code, org, types_csv in reviewed:
        key, code, org = site(key), restaurant_code(code), uid(org)
        types = tuple(uid(value.strip()) for value in types_csv.split(";"))
        if (key not in wokker or wokker[key][0] != code or code_counts[code] != 1
                or org not in cloud or key in verified or org in used or not 1 <= len(types) <= 8
                or len(set(types)) != len(types)):
            raise ValueError("Подтверждённая привязка недействительна или пересекается")
        verified[key] = (key, org, ";".join(types))
        used.add(org)

    items = []
    for key, (code, name) in sorted(wokker.items()):
        candidates = names.get(name, [])
        status = "review_required"
        if key in verified:
            org = verified[key][1]
            status = "reviewed"
        elif code_counts[code] != 1:
            org, status = None, "duplicate_code"
        elif code in evidence:
            sources = evidence[code]
            pair = sources[0]
            if (len(sources) == 1 and evidence_ids[pair[0]] == 1 and pair[0] in cloud
                    and pair[0] not in used and name == pair[1] == match_name(cloud[pair[0]])):
                org, status = pair[0], "tree_code_candidate"
            else:
                org, status = None, "conflicting_tree_evidence"
        elif len(candidates) != 1 or name_counts[name] != 1 or candidates[0] in used:
            org, status = None, "no_unambiguous_name_candidate"
        else:
            org = candidates[0]  # Candidate is never emitted into the verified map.
        items.append({"restaurant_key":key,"iiko_code":code,"status":status,
                      "candidate_organization_id":org,"candidate_name":cloud.get(org)})
    return items, sorted(verified.values())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("restaurants", "organizations", "preview"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--verified", type=Path)
    parser.add_argument("--tree-json", type=Path)
    parser.add_argument("--locations-out", type=Path)
    args = parser.parse_args()
    if args.locations_out and not args.verified:
        parser.error("--locations-out requires an independently reviewed --verified file")
    try:
        evidence = ()
        if args.tree_json:
            with args.tree_json.open(encoding="utf-8-sig") as stream:
                raw = stream.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("Слишком большое дерево iiko")
            evidence = tree_rows(json.loads(raw))
        items, locations = proposal(read_rows(args.restaurants, "restaurants"),
                                   read_rows(args.organizations, "organizations"),
                                   read_rows(args.verified, "verified") if args.verified else (),
                                   evidence)
        if args.locations_out and not locations:
            raise ValueError("Нет подтверждённых точек")
        with args.preview.open("x", encoding="utf-8") as stream:
            json.dump(items, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        if args.locations_out:
            # Output consists of reviewed keys and IDs only; not a production action.
            with args.locations_out.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(("restaurant_key", "organization_id", "attendance_type_ids"))
                writer.writerows(locations)
        print(json.dumps(dict(Counter(row["status"] for row in items)), sort_keys=True))
    except (OSError, UnicodeError, csv.Error, ValueError, RecursionError):
        print("Не удалось подготовить сверку: проверьте колонки, привязки и новые выходные файлы.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
