"""Reuse the pinned empty Debian26 CI engine, replacing only its synthetic payload."""
from pathlib import Path
import subprocess as sp
import sys

dst=Path(sys.argv[1])
sp.run([sys.executable,"-I",Path(__file__).parents[1]/"central_entry_source26/prepare_ci.py",str(dst)],check=True)
p=dst/"driver.sh";s=p.read_text()
old='python3 -I /code/tests/central_entry_source26/entry.py --local-build /inputs "$root/local" "$rev"\npython3 -I /code/tests/central_entry_source26/entry.py --synthetic "$root/local" "$rev"'
assert s.count(old)==1
p.write_text(s.replace(old,'python3 -I /base963/tests/central_entry_source26/entry.py --local-build /inputs "$root/base963" f4696942071ce9f24d0c84f086fe066fb341f8c9\npython3 -I /code/tests/central_history_physical/entry.py --synthetic "$root/base963" "$rev"'))
