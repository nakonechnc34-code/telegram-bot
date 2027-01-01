"""CI ONLY. Reuse the already proven isolated empty Debian 13 Docker26 harness; replace project-run tail with a build-only image staging step."""
from pathlib import Path
import subprocess as sp
import sys

dst=Path(sys.argv[1]); repo=Path(__file__).resolve().parents[2]
sp.run([sys.executable,"-I",repo/"tests/central_entry_source26/prepare_ci.py",str(dst)],check=True)
p=dst/"driver.sh";s=p.read_text()
old='python3 -I /code/tests/central_entry_source26/entry.py --local-build /inputs "$root/local" "$rev"\npython3 -I /code/tests/central_entry_source26/entry.py --synthetic "$root/local" "$rev"'
assert s.count(old)==1
p.write_text(s.replace(old,'''install -d -m 700 "$root/reader-kit" "$root/wheels"
install -m 400 /inputs/kit/stage_images.py /inputs/kit/read-source.tar.gz /inputs/kit/wheels.json /inputs/kit/check_context.py "$root/reader-kit"
cp /inputs/wheels/*.whl "$root/wheels/"
chmod 400 "$root/wheels/"*.whl
test -z "$(docker ps -aq)"
python3 -IB "$root/reader-kit/check_context.py" "$root/wheels"
python3 -IB "$root/reader-kit/stage_images.py" --build-off "$root/reader-state" "$root/wheels"
docker compose --project-name readers-staged-off --profile closed-off -f "$root/reader-state/compose.OFF.json" config --format json > "$root/rendered.json"
test -z "$(docker ps -aq)"
echo THREE_ACTUAL_READER_BUILD_ONLY_OK
'''))
