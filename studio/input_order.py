"""Natural filename ordering shared by the desktop ZIP queues."""
import re
from pathlib import Path


def filename_sort_key(path):
    """Sort by basename first, comparing embedded ASCII digits numerically."""
    path = Path(path)
    name = path.name.casefold()
    parts = tuple(
        (1, int(part)) if part.isascii() and part.isdecimal() else (0, part)
        for part in re.split(r"([0-9]+)", name)
    )
    # Deterministic tie-breaks for leading zeroes, case and identical basenames.
    return parts, name, path.name, str(path).casefold(), str(path)
