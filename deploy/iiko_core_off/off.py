"""One-shot diagnostic only. This image exposes no activation interface."""
import os
import sys

if (len(sys.argv) != 1 or os.getuid() != 10011 or sys.version_info[:3] != (3, 11, 18)
        or not sys.flags.isolated or not __debug__):
    raise SystemExit(78)

sys.path.insert(0, "/opt/core")
import qualifier

raise SystemExit(qualifier.main())
