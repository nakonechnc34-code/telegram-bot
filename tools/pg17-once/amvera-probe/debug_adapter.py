"""Synthetic test only, never included in the image/upload. Report failure location, not values."""
import runpy
import sys
import traceback
from pathlib import Path
import os

os.umask(0o077)
try:
    # Preserve the C exec argv (run, host, user), use the unchanged adapter's main.
    namespace=runpy.run_path("/test/real_adapter.py",run_name="fixture_adapter")
    namespace["main"]()
except Exception as exc:
    frames=traceback.extract_tb(exc.__traceback__)
    diagnostic=";".join(f"{Path(f.filename).name}:{f.lineno}:{f.name}" for f in frames)
    try:
        (Path("/state")/"fixture.failure").write_text(type(exc).__name__+":"+diagnostic)
    except Exception:
        pass
    sys.exit(1)
