"""Optional Elasticsearch bulk exporter for analytics and audit-friendly search."""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from typing import Any
from urllib.request import Request, urlopen


class ElasticsearchSink:
    def __init__(self, base_url: str, index_prefix: str, timeout_seconds: int = 30):
        self.base_url = base_url.rstrip("/")
        self.index_prefix = index_prefix.strip().lower()
        self.timeout_seconds = timeout_seconds

    def index_documents(self, documents: Iterable[Mapping[str, Any]]) -> int:
        timestamp = datetime.now(UTC)
        index = f"{self.index_prefix}-{timestamp:%Y.%m.%d}"
        lines: list[str] = []
        count = 0
        for document in documents:
            payload = dict(document)
            payload.setdefault("@timestamp", timestamp.isoformat())
            lines.append(json.dumps({"index": {"_index": index}}, separators=(",", ":")))
            lines.append(
                json.dumps(payload, default=str, ensure_ascii=False, separators=(",", ":"))
            )
            count += 1
        if not count:
            return 0
        body = ("\n".join(lines) + "\n").encode("utf-8")
        request = Request(
            f"{self.base_url}/_bulk",
            data=body,
            headers={"Content-Type": "application/x-ndjson"},
            method="POST",
        )
        with urlopen(request, timeout=self.timeout_seconds) as response:
            result = json.loads(response.read().decode("utf-8"))
        if result.get("errors"):
            failures = [
                item for item in result.get("items", []) if item.get("index", {}).get("error")
            ]
            raise RuntimeError(f"Elasticsearch rejected {len(failures)} document(s)")
        return count
