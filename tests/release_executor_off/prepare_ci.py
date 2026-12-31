"""Reuse the unchanged disposable Engine builder, replace only the test entry point."""
from pathlib import Path
import subprocess as sp
import sys

dst = Path(sys.argv[1])
sp.run([sys.executable, "-I", Path(__file__).parents[1] / "module_release_off/prepare_ci.py", dst],
       check=True)
driver = dst / "driver.sh"
script = driver.read_text()
entry = 'python3 -I /code/tests/module_release_off/run.py --synthetic "$root/base963" "$rev"'
if script.count(entry) != 1:
    raise SystemExit("HOLD driver")
driver.write_text(script.replace(entry,
    'python3 -I /code/tests/release_executor_off/checks.py --synthetic\n'
    'python3 -I /code/tests/release_executor_off/rehearse.py --synthetic "$root/base963" "$rev"\n'
    'python3 -I /code/tests/release_executor_off/closed/scenario.py --synthetic "$root/base963" "$rev"'))
