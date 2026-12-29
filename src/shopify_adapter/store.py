"""Small JSON files in the tool's own data folder, written atomically and readable by this process only."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any


class JsonFile:
    def __init__(self, data_dir: Path, name: str) -> None:
        self.file = Path(data_dir) / name

    def read(self) -> dict[str, Any]:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return data if isinstance(data, dict) else {}

    def write(self, data: dict[str, Any]) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.file)
