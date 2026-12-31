"""Adapt only the synthetic payload of a pinned CI-only exact Debian test Engine."""
from pathlib import Path
import subprocess as sp
import sys

COMPAT = "da842082ee0d86d5238aadf6f8ce38851e6b9bab"
BUNDLE = "entry-c38418a3a908f80a6838cb773ed09adb0ed46704.tar.gz"


def fetch(name):
    return sp.check_output(["git", "show", f"{COMPAT}:tests/portable_compat26/{name}"], text=True)


def between(script, begin, end, replacement):
    if script.count(begin) != 1 or script.count(end) != 1 or script.index(end) <= script.index(begin):
        raise SystemExit("HOLD runner shape")
    return script[:script.index(begin)] + replacement + script[script.index(end):]


if __name__ == "__main__":
    dst = Path(sys.argv[1])
    dst.mkdir(mode=0o700)
    script = fetch("rehearse.sh")
    script = between(script, "sha=362a7bbef172", "dpkg-query ",
                     f'file="/bundle/{BUNDLE}"\ntest -r "$file"\n')
    # The launcher checks the input checksum itself before extracting into a private
    # directory. Omit the old bundle-specific extraction and foreground #951 actions.
    script = between(script, 'mkdir "$root/bundle"', 'touch "$root/empty"', "")
    script = between(script, '  if test -f "$root/state/state.json"', '  if test -n "$daemon"', "")
    script = between(script, "# Execute the actual unchanged #951 artifact",
                     'test -z "$(docker ps -aq)"',
                     'python3 -I /launcher.py --synthetic "$file"\n')
    script = script.replace("COMPAT26_OFFLINE_REHEARSAL_OK", "ENTRY26_VERIFIED_AND_CLEAN")
    (dst / "Dockerfile").write_text(fetch("Dockerfile"))
    (dst / "driver.sh").write_text(script)
