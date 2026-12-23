"""One-off history: preview by default; apply only when explicitly agreed."""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import Counter
from datetime import date, datetime, timedelta

import db
from routes.sales import _recalc_summary, _save_records
from utils.iiko_sales_history import history_batch, history_inventory
from utils.iiko_sales_worker import CLOCK, configured_cards


def split_range(start, end):
    cursor = start
    while cursor <= end:
        last = min(cursor + timedelta(days=6), end)
        yield cursor, last
        cursor = last + timedelta(days=1)


async def run(start, end, restaurants, apply, *, coverage=False):
    await db.init_async_pool()
    pool = db.get_pool()
    counts = Counter()
    try:
        cards = {card.restaurant_key: card for card in await configured_cards(pool)}
        if not cards or set(restaurants) - cards.keys():
            print(json.dumps({"error": "Есть рестораны без действующего сопоставления."}, ensure_ascii=False))
            return 2
        keys = sorted(set(restaurants) if restaurants else cards)
        if coverage:
            report = await history_inventory(pool, keys, start, end)
            print(json.dumps({"mode": "coverage", "start": start.isoformat(), "end": end.isoformat(),
                              "restaurants": report}, ensure_ascii=False))
            return 0
        # Reject ambiguous configured points even when only one was selected.
        identities = Counter((card.name.strip().casefold(), card.code.strip().casefold()) for card in cards.values())
        if any(identities[(cards[key].name.strip().casefold(), cards[key].code.strip().casefold())] != 1
               for key in keys):
            print(json.dumps({"error": "Выбранная точка имеет неоднозначное сопоставление iiko."}, ensure_ascii=False))
            return 2
        for first, last in split_range(start, end):
            for key in keys:
                try:
                    result = await history_batch(pool, cards[key], first, last, apply=apply,
                                                 save_records=_save_records, recalc_summary=_recalc_summary)
                except Exception as exc:
                    # No credentials or raw response contents in a run log.
                    print(json.dumps({"restaurant": key, "start": first.isoformat(), "end": last.isoformat(),
                                      "error": type(exc).__name__}), flush=True)
                    return 1
                counts.update(result.values())
                print(json.dumps({"restaurant": key,
                                  "days": {day.isoformat(): state for day, state in result.items()}},
                                 ensure_ascii=False), flush=True)
                if any(state != "existing" for state in result.values()):
                    await asyncio.sleep(30)
        print(json.dumps({"mode": "apply" if apply else "preview", "summary": counts}, ensure_ascii=False))
    finally:
        await db.close_async_pool()
    return 0


def main():
    parser = argparse.ArgumentParser(description="Догрузить только пропуски в истории WOKKER Sales")
    parser.add_argument("--from", dest="start", type=date.fromisoformat, required=True)
    parser.add_argument("--to", dest="end", type=date.fromisoformat, required=True)
    parser.add_argument("--restaurant", action="append", default=[], metavar="КЛЮЧ")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Записывать пустые даты после согласования")
    mode.add_argument("--coverage", action="store_true", help="Только покрытие локальной базы, без обращения к iiko")
    args = parser.parse_args()
    today = datetime.now(CLOCK).date()
    max_days = 367 if args.coverage else 31
    if not 0 <= (args.end - args.start).days < max_days or args.end >= today - timedelta(days=1):
        parser.error(f"Нужен период не более {max_days} дней до позавчера включительно.")
    return asyncio.run(run(args.start, args.end, args.restaurant, args.apply, coverage=args.coverage))


if __name__ == "__main__":
    raise SystemExit(main())
