"""Resolve one regular upload beneath the configured storage directory."""
import os
import re


def upload_file(directory, name):
    if (not name or name in (".", "..") or len(name) > 255
            or not re.fullmatch(r"[\w .()+,@-]+", name)):
        return None
    root = os.path.realpath(directory)
    candidate = os.path.abspath(os.path.join(root, os.path.basename(name)))
    if not candidate.startswith(root + os.sep) or os.path.dirname(candidate) != root:
        return None
    if os.path.islink(candidate) or not os.path.isfile(candidate):
        return None
    return candidate
