"""Reserved standalone stop-list process boundary (OFF / HOLD).

Never imports the web app, provider client, DB pool, or test transports.
Do not start a live worker until the shared collector, durable dispatch role,
recipient and POS freshness contracts have been provisioned and reviewed.
"""
import json
import os

MODE = "WOKKER_STOPLIST_WORKER_MODE"


def main():
    mode = os.getenv(MODE, "off")
    if mode == "off":
        print(json.dumps({"contract": 1, "state": "off", "ready": False}))
        return 0
    # Deliberately refuse even an explicit external flag. Source qualification,
    # plan storage and mock outbox proof are not production send permission.
    print(json.dumps({"contract": 1, "state": "hold", "ready": False,
                      "reason": "runtime_contract_not_provisioned"
                      if mode == "external" else "invalid_mode"}))
    return 78


if __name__ == "__main__":
    raise SystemExit(main())
