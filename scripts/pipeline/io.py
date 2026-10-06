from __future__ import annotations
import hashlib, json, subprocess
from pathlib import Path

class Blocked(RuntimeError):
    def __init__(self, code: str, message: str, **data):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.data = {"message": message, **data}

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

def write_json(path, value, compact=False):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":") if compact else None, indent=None if compact else 2)
    path.write_text(text + ("" if compact else "\n"), encoding="utf-8")

def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
