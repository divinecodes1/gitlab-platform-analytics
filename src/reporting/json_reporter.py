"""JSON snapshot writer."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from src.utils.helpers import write_json


def write_json_report(path: str | Path, payload: Any) -> Path:
    destination = Path(path)
    write_json(destination, payload)
    return destination

