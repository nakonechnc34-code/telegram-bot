"""Generate the test-only empty Debian26 Engine harness; never shipped to the VPS."""
from pathlib import Path
import subprocess as sp
import sys

dst=Path(sys.argv[1])
sp.run([sys.executable,"-I",Path(__file__).parents[1]/"central_entry_compat26/prepare_ci.py",str(dst)],check=True)
p=dst/"driver.sh";s=p.read_text()
old='file="/bundle/entry-c38418a3a908f80a6838cb773ed09adb0ed46704.tar.gz"\ntest -r "$file"'
assert s.count(old)==1
s=s.replace(old,'test -r /inputs/base.tar')
old='python3 -I /launcher.py --synthetic "$file"'
assert s.count(old)==1
s=s.replace(old,'''docker image load -i /inputs/base.tar
rev=$(git -c safe.directory=/code -C /code rev-parse HEAD)
python3 -I /code/tests/central_entry_source26/entry.py --local-build /inputs "$root/local" "$rev"
python3 -I /code/tests/central_entry_source26/entry.py --synthetic "$root/local" "$rev"''')
p.write_text(s)
d=dst/"Dockerfile"
with d.open("a") as f:f.write("\nRUN apt-get update -qq && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*\n")
