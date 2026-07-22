"""Minimal read-only HTTP service for health, metrics, and the latest snapshot."""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from src.reporting.prometheus_exporter import render_prometheus_metrics
from src.utils.helpers import read_json

LOGGER = logging.getLogger(__name__)


class AnalyticsState:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir

    @property
    def snapshot_path(self) -> Path:
        return self.output_dir / "analysis_snapshot.json"

    def snapshot(self) -> dict[str, Any]:
        payload = read_json(self.snapshot_path, default={})
        return payload if isinstance(payload, dict) else {}

    def metrics(self) -> str:
        persisted = self.output_dir / "metrics.prom"
        if persisted.exists():
            return persisted.read_text(encoding="utf-8")
        snapshot = self.snapshot()
        kpis = snapshot.get("kpis", {})
        return render_prometheus_metrics(kpis if isinstance(kpis, dict) else {}, snapshot)

    def health(self) -> tuple[HTTPStatus, dict[str, Any]]:
        if not self.snapshot_path.exists():
            return HTTPStatus.SERVICE_UNAVAILABLE, {
                "status": "starting",
                "snapshot_available": False,
            }
        modified = datetime.fromtimestamp(self.snapshot_path.stat().st_mtime, tz=UTC)
        return HTTPStatus.OK, {
            "status": "ok",
            "snapshot_available": True,
            "snapshot_updated_at": modified.isoformat(),
        }


def _handler(state: AnalyticsState) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        server_version = "GitLabAnalytics/0.1"

        def _send(self, status: HTTPStatus, body: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 - BaseHTTPRequestHandler contract
            path = self.path.split("?", 1)[0].rstrip("/") or "/"
            if path == "/health":
                status, payload = state.health()
                self._send(
                    status,
                    json.dumps(payload, separators=(",", ":")).encode("utf-8"),
                    "application/json; charset=utf-8",
                )
                return
            if path == "/metrics":
                self._send(
                    HTTPStatus.OK,
                    state.metrics().encode("utf-8"),
                    "text/plain; version=0.0.4; charset=utf-8",
                )
                return
            if path == "/api/v1/summary":
                payload = state.snapshot()
                public = {
                    "generated_at": payload.get("generated_at"),
                    "source": payload.get("source"),
                    "kpis": payload.get("kpis", {}),
                    "summary_provider": payload.get("summary_provider", "rules"),
                }
                self._send(
                    HTTPStatus.OK,
                    json.dumps(public, separators=(",", ":")).encode("utf-8"),
                    "application/json; charset=utf-8",
                )
                return
            self._send(
                HTTPStatus.NOT_FOUND,
                b'{"error":"not_found"}',
                "application/json; charset=utf-8",
            )

        def log_message(self, format_string: str, *args: object) -> None:
            LOGGER.info("http %s", format_string % args)

    return Handler


def serve(output_dir: Path, host: str = "0.0.0.0", port: int = 8080) -> None:
    state = AnalyticsState(output_dir)
    server = ThreadingHTTPServer((host, port), _handler(state))
    LOGGER.info("Serving analytics endpoints on http://%s:%d", host, port)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        LOGGER.info("Stopping analytics service")
    finally:
        server.server_close()
