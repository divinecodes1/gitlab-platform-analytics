"""Validate configuration, sample data, and dashboard contracts offline."""

from __future__ import annotations

import json
import re
import sys
import tomllib
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.reporting.prometheus_exporter import METRICS  # noqa: E402


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Invalid JSON: {path.relative_to(ROOT)}: {exc}") from exc


def validate_ndjson(path: Path) -> list[dict[str, Any]]:
    objects: list[dict[str, Any]] = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid NDJSON: {path.relative_to(ROOT)}:{number}: {exc}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"NDJSON object required: {path.relative_to(ROOT)}:{number}")
        objects.append(payload)
    return objects


def validate_yaml(path: Path) -> int:
    try:
        documents = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"Invalid YAML: {path.relative_to(ROOT)}: {exc}") from exc
    if not documents or all(document is None for document in documents):
        raise ValueError(f"Empty YAML: {path.relative_to(ROOT)}")
    return len(documents)


def validate_toml(path: Path) -> None:
    try:
        tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"Invalid TOML: {path.relative_to(ROOT)}: {exc}") from exc


def validate_grafana_contract(dashboard: dict[str, Any]) -> int:
    expressions: list[str] = []
    panels = dashboard.get("panels", [])
    if not isinstance(panels, list) or not panels:
        raise ValueError("Grafana dashboard must contain panels")
    for panel in panels:
        if not isinstance(panel, dict):
            continue
        for target in panel.get("targets", []):
            if isinstance(target, dict):
                expressions.append(str(target.get("expr", "")))
    used = set(re.findall(r"gitlab_analytics_[A-Za-z0-9_]+", " ".join(expressions)))
    exported = {metric_name for metric_name, _help in METRICS.values()}
    exported.update(
        {
            "gitlab_analytics_inactive_age_bucket",
            "gitlab_analytics_namespace_storage_bytes",
            "gitlab_analytics_namespace_cleanup_potential_bytes",
        }
    )
    missing = used - exported
    if missing:
        raise ValueError(f"Grafana references unknown metric(s): {sorted(missing)}")
    return len(panels)


def validate_kibana_references(objects: list[dict[str, Any]]) -> None:
    available = {
        (str(item.get("type")), str(item.get("id")))
        for item in objects
        if item.get("type") and item.get("id")
    }
    missing: list[tuple[str, str]] = []
    for item in objects:
        for reference in item.get("references", []):
            key = (str(reference.get("type")), str(reference.get("id")))
            if key not in available:
                missing.append(key)
    if missing:
        raise ValueError(f"Kibana references missing saved object(s): {sorted(set(missing))}")


def main() -> int:
    json_paths = sorted((ROOT / "data" / "sample").glob("*.json")) + sorted(
        (ROOT / "dashboards").glob("*.json")
    )
    for path in json_paths:
        load_json(path)

    kibana_path = ROOT / "dashboards" / "kibana-dashboard.ndjson"
    kibana_objects = validate_ndjson(kibana_path)
    validate_kibana_references(kibana_objects)

    yaml_paths = [ROOT / ".gitlab-ci.yml", ROOT / "docker-compose.yml"]
    yaml_paths.extend(sorted((ROOT / "k8s").glob("*.yaml")))
    yaml_paths.extend(sorted((ROOT / "monitoring").rglob("*.yml")))
    yaml_paths.extend(sorted((ROOT / "security").glob("*.yaml")))
    yaml_documents = sum(validate_yaml(path) for path in yaml_paths)

    toml_paths = [ROOT / "pyproject.toml", ROOT / "security" / "gitleaks.toml"]
    for path in toml_paths:
        validate_toml(path)

    dashboard = load_json(ROOT / "dashboards" / "grafana-dashboard.json")
    if not isinstance(dashboard, dict):
        raise ValueError("Grafana dashboard root must be a JSON object")
    panel_count = validate_grafana_contract(dashboard)

    print(
        f"Assets valid: {len(json_paths)} JSON files, {len(kibana_objects)} Kibana objects, "
        f"{yaml_documents} YAML documents, {len(toml_paths)} TOML files, {panel_count} Grafana panels"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except ValueError as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc
