"""Same pinned Debian26 empty Engine. Build prior #963 once, test armed contract on generated data."""
from pathlib import Path
import subprocess as sp
import sys
dst=Path(sys.argv[1])
sp.run([sys.executable,"-I",Path(__file__).parents[1]/"central_history_physical/prepare_ci.py",str(dst)],check=True)
p=dst/"driver.sh";s=p.read_text()
old='python3 -I /code/tests/central_history_physical/entry.py --synthetic "$root/base963" "$rev"'
assert s.count(old)==1
p.write_text(s.replace(old,'python3 -I /code/tests/central_history_armed/entry.py --synthetic "$root/base963" "$rev"'))
