"""Consume sorted fixture row hashes; emit only table inventory/count/multiset digest."""
import hashlib
import json
import re
import sys


def main():
    expected = {(t["schema"], t["name"]) for t in json.load(open(sys.argv[1]))["tables"]}
    result = []
    seen = set()
    table = None
    for line in sys.stdin:
        entry = json.loads(line)
        if isinstance(entry, list) and len(entry) == 3 and entry[0] == "table":
            assert table is None
            table = tuple(entry[1:])
            assert table in expected and table not in seen
            seen.add(table)
            h = hashlib.sha256()
            count = 0
            previous = ""
        elif isinstance(entry, list) and len(entry) == 2 and entry[0] == "row":
            assert table is not None
            value = entry[1]
            assert isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value)
            assert previous <= value
            previous = value
            h.update(bytes.fromhex(value))
            count += 1
        elif entry == ["end"]:
            assert table is not None
            result.append([*table, count, h.hexdigest()])
            table = None
        else:
            raise ValueError("unexpected record")
    assert table is None and seen == expected
    print(json.dumps(sorted(result), ensure_ascii=True, separators=(",", ":")))


if __name__ == "__main__":
    try:
        main()
    except (AssertionError, KeyError, TypeError, ValueError, IndexError):
        print("HOLD row parity stream", file=sys.stderr)
        sys.exit(2)
