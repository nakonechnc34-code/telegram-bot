"""Independent inert entrypoint. Does not import any application package."""
import sys
if sys.argv[1:]==["--off"]:
    print("NOTIFICATIONS_OFF_NO_RUNTIME")
    raise SystemExit(0)
raise SystemExit(78)
