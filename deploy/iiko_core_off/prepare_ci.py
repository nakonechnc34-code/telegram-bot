"""Use #963's pinned disconnected Docker 26 harness in the #976 two-phase pattern."""
from pathlib import Path
import subprocess as sp
import sys

dst = Path(sys.argv[1])
sp.run([sys.executable, "-I", Path(__file__).parents[2] / "tests/central_entry_source26/prepare_ci.py",
        dst], check=True)
driver = dst / "driver.sh"
script = driver.read_text()
entry = ('python3 -I /code/tests/central_entry_source26/entry.py --local-build /inputs "$root/local" "$rev"\n'
         'python3 -I /code/tests/central_entry_source26/entry.py --synthetic "$root/local" "$rev"')
if script.count(entry) != 1:
    raise SystemExit("HOLD harness drift")
driver.write_text(script.replace(entry, 'python3 -I /code/deploy/iiko_core_off/ci.py --synthetic "$rev"'))
