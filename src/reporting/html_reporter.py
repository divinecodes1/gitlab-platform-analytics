"""Self-contained HTML executive report with escaped analytics evidence."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from html import escape
from pathlib import Path
from typing import Any

from src.utils.helpers import atomic_write_text


def _label(value: str) -> str:
    return value.replace("_", " ").strip().title()


def _display(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:,.2f}"
    if isinstance(value, (list, tuple)):
        return "; ".join(map(str, value))
    return str(value if value is not None else "")


def render_html_report(analysis: Mapping[str, Any]) -> str:
    kpis = analysis.get("kpis", {})
    if not isinstance(kpis, Mapping):
        kpis = {}
    candidates = analysis.get("cleanup_candidates", [])
    if not isinstance(candidates, Sequence):
        candidates = []

    cards = "".join(
        f'<article class="card"><span>{escape(_label(str(key)))}</span>'
        f"<strong>{escape(_display(value))}</strong></article>"
        for key, value in kpis.items()
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    )
    rows: list[str] = []
    for candidate in candidates[:20]:
        if not isinstance(candidate, Mapping):
            continue
        rows.append(
            "<tr>"
            f"<td>{escape(_display(candidate.get('path_with_namespace') or candidate.get('project_name')))}</td>"
            f"<td>{escape(_display(candidate.get('cleanup_priority') or candidate.get('risk')))}</td>"
            f"<td>{escape(_display(candidate.get('cleanup_score')))}</td>"
            f"<td>{escape(_display(candidate.get('reason') or candidate.get('reasons')))}</td>"
            f"<td>{escape(_display(candidate.get('storage_cleanup_potential_mb', 0)))}</td>"
            "</tr>"
        )

    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>GitLab Platform Analytics</title>
  <style>
    :root {{ color-scheme: light dark; font-family: Inter, system-ui, sans-serif; }}
    body {{ max-width: 1200px; margin: 0 auto; padding: 2rem; line-height: 1.5; }}
    .meta, footer {{ color: #6b7280; }}
    .cards {{ display: grid; grid-template-columns: repeat(auto-fit,minmax(190px,1fr)); gap: 1rem; }}
    .card {{ border: 1px solid #9ca3af55; border-radius: .75rem; padding: 1rem; }}
    .card span, .card strong {{ display: block; }} .card strong {{ font-size: 1.6rem; }}
    .table-wrap {{ overflow-x: auto; }} table {{ width: 100%; border-collapse: collapse; }}
    th, td {{ border-bottom: 1px solid #9ca3af55; padding: .7rem; text-align: left; vertical-align: top; }}
    .notice {{ border-left: .3rem solid #f59e0b; padding: .8rem 1rem; background: #f59e0b15; }}
  </style>
</head>
<body>
  <h1>GitLab Platform Analytics</h1>
  <p class="meta">Generated {escape(_display(analysis.get("generated_at")))} · source {escape(_display(analysis.get("source")))}</p>
  <p class="notice"><strong>Review only.</strong> Findings are candidates for investigation, not authorization to archive or delete resources.</p>
  <h2>Platform KPIs</h2>
  <section class="cards">{cards}</section>
  <h2>Top cleanup review candidates</h2>
  <div class="table-wrap"><table>
    <thead><tr><th>Project</th><th>Priority</th><th>Score</th><th>Evidence</th><th>Reclaim MB</th></tr></thead>
    <tbody>{"".join(rows) or '<tr><td colspan="5">No candidates found.</td></tr>'}</tbody>
  </table></div>
  <footer><p>Validate ownership, retention, legal, and recovery requirements before any change.</p></footer>
</body>
</html>
"""


def write_html_report(path: str | Path, analysis: Mapping[str, Any]) -> Path:
    destination = Path(path)
    atomic_write_text(destination, render_html_report(analysis))
    return destination
