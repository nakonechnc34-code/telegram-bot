"""No app import, startup, socket, migration, worker or credential path."""
import sys
if __name__=="__main__":
    if sys.argv[1:]==["--off"]:
        print("PORTAL_FULL_IMAGE_STAGED_OFF_NO_RUNTIME_NO_DATABASE")
        raise SystemExit(0)
    print("PORTAL_IMAGE_OFF_START_BLOCKED")
    raise SystemExit(78)
