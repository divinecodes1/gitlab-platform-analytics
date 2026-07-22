"""Deterministic CSV report writer."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from src.reporting.common import as_mapping, cell, ensure_path
from src.utils.helpers import atomic_write_text


def write_csv(
    path: str | Path,
    rows: Iterable[Any],
    *,
    fieldnames: Sequence[str] | None = None,
) -> Path:
    normalized = [as_mapping(row) for row in rows]
    if fieldnames is None:
        fieldnames = sorted({key for row in normalized for key in row})
    fieldnames = list(fieldnames)

    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=fieldnames, extrasaction="ignore")
    writer.writeheader()
    for row in normalized:
        writer.writerow({name: cell(row.get(name)) for name in fieldnames})

    destination = ensure_path(path)
    atomic_write_text(destination, buffer.getvalue())
    return destination

