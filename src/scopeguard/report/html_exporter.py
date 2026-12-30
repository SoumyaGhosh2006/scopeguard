"""Standalone offline HTML5 report exporter for ScopeGuard outputs."""

from __future__ import annotations

import html
import math
from pathlib import Path

from scopeguard.ir import AuditRouteFinding, CheckOutput, Violation, normalize_repo_path

_RADAR_VIEWBOX_WIDTH = 500
_RADAR_VIEWBOX_HEIGHT = 340
_RADAR_CX = 250.0
_RADAR_CY = 170.0
_RADAR_RADIUS = 100.0
_RADAR_GRID_LEVELS = (0.25, 0.50, 0.75, 1.00)

_IMPACT_NODES_SCALE = 10.0
_MISSING_COCHANGES_SCALE = 5.0

_INLINE_CSS = """\
:root {
  --bg: #0f172a;
  --surface: #1e293b;
  --surface-alt: #0b1220;
  --border: #334155;
  --text: #e2e8f0;
  --muted: #94a3b8;
  --accent: #38bdf8;
  --pass-bg: rgba(16, 185, 129, 0.16);
  --pass-fg: #34d399;
  --pass-border: rgba(52, 211, 153, 0.4);
  --block-bg: rgba(244, 63, 94, 0.16);
  --block-fg: #fb7185;
  --block-border: rgba(251, 113, 133, 0.45);
  --warn-bg: rgba(245, 158, 11, 0.16);
  --warn-fg: #fbbf24;
  --warn-border: rgba(251, 191, 36, 0.4);
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 24px 16px 48px;
  background: var(--bg);
  color: var(--text);
  font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
  line-height: 1.5;
}
.container {
  max-width: 1200px;
  margin: 0 auto;
  display: flex;
  flex-direction: column;
  gap: 20px;
}
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 20px;
}
.header-top {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
}
.title-group h1 {
  margin: 0;
  font-size: 1.35rem;
  font-weight: 700;
  letter-spacing: -0.01em;
}
.subtitle {
  margin: 4px 0 0;
  color: var(--muted);
  font-size: 0.875rem;
}
.pill-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.badge {
  display: inline-flex;
  align-items: center;
  padding: 4px 12px;
  border-radius: 999px;
  font-size: 0.78rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  border: 1px solid transparent;
}
.badge-pass {
  background: var(--pass-bg);
  color: var(--pass-fg);
  border-color: var(--pass-border);
}
.badge-block {
  background: var(--block-bg);
  color: var(--block-fg);
  border-color: var(--block-border);
}
.badge-warn {
  background: var(--warn-bg);
  color: var(--warn-fg);
  border-color: var(--warn-border);
}
.meta-pill {
  display: inline-flex;
  align-items: center;
  padding: 4px 10px;
  border-radius: 8px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  color: var(--muted);
  font-size: 0.8rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.meta-pill strong {
  color: var(--text);
  margin-left: 6px;
}
.metrics-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 12px;
}
.metric-card {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
}
.metric-label {
  color: var(--muted);
  font-size: 0.75rem;
  text-transform: uppercase;
  letter-spacing: 0.05em;
}
.metric-value {
  margin-top: 4px;
  font-size: 1.25rem;
  font-weight: 700;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.viz-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(340px, 1fr));
  gap: 20px;
}
.section-title {
  margin: 0 0 12px;
  font-size: 1rem;
  font-weight: 600;
}
.radar-wrap {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}
.radar-svg {
  width: 100%;
  max-width: 500px;
  height: auto;
  display: block;
}
.radar-grid {
  fill: none;
  stroke: #334155;
  stroke-width: 1;
}
.radar-axis {
  stroke: #475569;
  stroke-width: 1;
  stroke-dasharray: 3 3;
}
.radar-data {
  fill: rgba(56, 189, 248, 0.25);
  stroke: var(--accent);
  stroke-width: 2.25;
  stroke-linejoin: round;
}
.radar-dot {
  fill: var(--accent);
  stroke: var(--bg);
  stroke-width: 1.5;
}
.radar-label {
  fill: var(--text);
  font-size: 11px;
  font-weight: 600;
}
.radar-score {
  fill: var(--muted);
  font-size: 10px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.radar-legend {
  width: 100%;
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 8px;
}
.radar-legend-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: 6px 10px;
  border-radius: 8px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  font-size: 0.8rem;
}
.placeholder-slot {
  display: flex;
  flex-direction: column;
  justify-content: center;
  align-items: center;
  text-align: center;
  min-height: 280px;
  padding: 24px;
  border: 1.5px dashed #475569;
  border-radius: 10px;
  background: var(--surface-alt);
  color: var(--muted);
}
.placeholder-slot strong {
  color: var(--text);
  margin-bottom: 6px;
}
.table-wrap {
  overflow-x: auto;
  border: 1px solid var(--border);
  border-radius: 10px;
}
table {
  width: 100%;
  border-collapse: collapse;
  font-size: 0.875rem;
}
thead th {
  background: var(--surface-alt);
  color: var(--muted);
  text-align: left;
  padding: 10px 12px;
  font-size: 0.75rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  border-bottom: 1px solid var(--border);
}
tbody td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}
tbody tr:last-child td {
  border-bottom: none;
}
tbody tr:hover {
  background: rgba(148, 163, 184, 0.05);
}
code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.82rem;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 5px;
  padding: 2px 6px;
  color: #bae6fd;
}
.method-pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 6px;
  background: rgba(56, 189, 248, 0.14);
  border: 1px solid rgba(56, 189, 248, 0.35);
  color: #7dd3fc;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.78rem;
  font-weight: 700;
}
.check-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.check-pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--warn-bg);
  border: 1px solid var(--warn-border);
  color: var(--warn-fg);
  font-size: 0.75rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}
.empty-state {
  padding: 20px;
  border-radius: 10px;
  background: var(--surface-alt);
  border: 1px solid var(--border);
  color: var(--muted);
  font-size: 0.9rem;
}
"""


def _escape(value: object) -> str:
    """Escape any dynamic value for safe HTML5 interpolation."""
    return html.escape(str(value), quote=True)


def _display_path(raw_path: str) -> str:
    """Normalize repo-relative paths to POSIX format without crashing on edge inputs."""
    if not raw_path:
        return ""
    try:
        return normalize_repo_path(raw_path)
    except ValueError:
        return str(raw_path).replace("\\", "/")


def _safe_float(value: object, default: float = 0.0) -> float:
    """Convert a metric value to a finite float, falling back to default."""
    if isinstance(value, bool):
        return float(int(value))
    if isinstance(value, (int, float)):
        numeric = float(value)
        return numeric if math.isfinite(numeric) else default
    try:
        numeric = float(str(value))
        return numeric if math.isfinite(numeric) else default
    except (TypeError, ValueError):
        return default


def _clamp01(value: float) -> float:
    """Clamp a numeric score cleanly into [0.0, 1.0]."""
    if not math.isfinite(value):
        return 0.0
    return max(0.0, min(1.0, value))


def _normalize_radar_axes(
    metrics: dict[str, float | int],
) -> tuple[tuple[str, float, float], ...]:
    """Compute normalized [0.0, 1.0] scores and angles for the 4 radar axes."""
    impact_radius = _clamp01(
        _safe_float(metrics.get("impacted_nodes", 0.0)) / _IMPACT_NODES_SCALE
    )
    bloat_ratio = _clamp01(_safe_float(metrics.get("bloat_ratio", 0.0)))
    cochange_gaps = _clamp01(
        _safe_float(metrics.get("missing_cochanges", 0.0)) / _MISSING_COCHANGES_SCALE
    )
    dynamic_ratio = _safe_float(metrics.get("dynamic_ratio", 1.0), default=1.0)
    dynamic_uncertainty = _clamp01(1.0 - dynamic_ratio)

    return (
        ("Impact Radius", -math.pi / 2.0, impact_radius),
        ("Bloat Ratio", 0.0, bloat_ratio),
        ("Co-Change Gaps", math.pi / 2.0, cochange_gaps),
        ("Dynamic Uncertainty", math.pi, dynamic_uncertainty),
    )


def _polar_point(angle: float, radius: float) -> tuple[float, float]:
    """Convert polar offset from radar center to deterministic SVG (x, y) coordinates."""
    return (
        _RADAR_CX + radius * math.cos(angle),
        _RADAR_CY + radius * math.sin(angle),
    )


def _render_risk_radar_svg(metrics: dict[str, float | int]) -> str:
    """Render an inline deterministic 4-axis Risk Radar SVG chart."""
    axes = _normalize_radar_axes(metrics)

    grid_polygons: list[str] = []
    for level in _RADAR_GRID_LEVELS:
        ring_points = " ".join(
            f"{x:.2f},{y:.2f}"
            for _, angle, _ in axes
            for x, y in (_polar_point(angle, _RADAR_RADIUS * level),)
        )
        grid_polygons.append(f'<polygon class="radar-grid" points="{ring_points}" />')

    axis_lines: list[str] = []
    for _, angle, _ in axes:
        end_x, end_y = _polar_point(angle, _RADAR_RADIUS)
        axis_lines.append(
            f'<line class="radar-axis" x1="{_RADAR_CX:.2f}" y1="{_RADAR_CY:.2f}" '
            f'x2="{end_x:.2f}" y2="{end_y:.2f}" />'
        )

    data_coords = [_polar_point(angle, _RADAR_RADIUS * score) for _, angle, score in axes]
    data_points = " ".join(f"{x:.2f},{y:.2f}" for x, y in data_coords)
    data_polygon = f'<polygon class="radar-data" points="{data_points}" />'
    data_dots = "".join(
        f'<circle class="radar-dot" cx="{x:.2f}" cy="{y:.2f}" r="4" />'
        for x, y in data_coords
    )

    axis_labels: list[str] = []
    for idx, (label, angle, score) in enumerate(axes):
        if idx == 0:
            lx, ly = _RADAR_CX, _RADAR_CY - _RADAR_RADIUS - 26.0
            anchor = "middle"
        elif idx == 1:
            lx, ly = _RADAR_CX + _RADAR_RADIUS + 14.0, _RADAR_CY - 2.0
            anchor = "start"
        elif idx == 2:
            lx, ly = _RADAR_CX, _RADAR_CY + _RADAR_RADIUS + 20.0
            anchor = "middle"
        else:
            lx, ly = _RADAR_CX - _RADAR_RADIUS - 14.0, _RADAR_CY - 2.0
            anchor = "end"

        axis_labels.append(
            f'<text class="radar-label" x="{lx:.2f}" y="{ly:.2f}" '
            f'text-anchor="{anchor}">{_escape(label)}</text>'
            f'<text class="radar-score" x="{lx:.2f}" y="{ly + 14.0:.2f}" '
            f'text-anchor="{anchor}">{_escape(f"{score:.2f}")}</text>'
        )

    legend_items = "".join(
        "<div class=\"radar-legend-item\">"
        f"<span>{_escape(label)}</span>"
        f"<code>{_escape(f'{score:.2f}')}</code>"
        "</div>"
        for label, _, score in axes
    )

    svg = (
        f'<svg class="radar-svg" viewBox="0 0 {_RADAR_VIEWBOX_WIDTH} {_RADAR_VIEWBOX_HEIGHT}" '
        'role="img" aria-label="4-axis ScopeGuard Risk Radar">'
        + "".join(grid_polygons)
        + "".join(axis_lines)
        + data_polygon
        + data_dots
        + "".join(axis_labels)
        + "</svg>"
    )
    return f'<div class="radar-wrap">{svg}<div class="radar-legend">{legend_items}</div></div>'


def _severity_badge_class(severity: str) -> str:
    return "badge-block" if severity.upper() == "BLOCK" else "badge-warn"


def _render_violations_table(violations: tuple[Violation, ...]) -> str:
    """Render all Violation records into an escaped HTML5 table."""
    if not violations:
        return '<div class="empty-state">No violations detected in this run.</div>'

    rows: list[str] = []
    for violation in violations:
        sev_class = _severity_badge_class(violation.severity)
        location = f"{_display_path(violation.file_path)}:{violation.line}"
        rows.append(
            "<tr>"
            f'<td><span class="badge {sev_class}">{_escape(violation.severity)}</span></td>'
            f"<td><code>{_escape(violation.rule_id)}</code></td>"
            f"<td><code>{_escape(location)}</code></td>"
            f"<td><code>{_escape(violation.symbol)}</code></td>"
            f"<td>{_escape(violation.message)}</td>"
            f"<td>{_escape(violation.suggested_action)}</td>"
            "</tr>"
        )

    return (
        '<div class="table-wrap">'
        "<table>"
        "<thead><tr>"
        "<th>Severity</th>"
        "<th>Rule ID</th>"
        "<th>Location</th>"
        "<th>Symbol</th>"
        "<th>Message</th>"
        "<th>Suggested Action</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
        "</div>"
    )


def _render_route_findings_table(findings: tuple[AuditRouteFinding, ...]) -> str:
    """Render Tier 2 AuditRouteFinding records into an escaped HTML5 table."""
    if not findings:
        return '<div class="empty-state">No Tier 2 audit route findings recorded.</div>'

    rows: list[str] = []
    for finding in findings:
        location = f"{_display_path(finding.file_path)}:{finding.line}"
        if finding.missing_checks:
            checks_html = (
                '<div class="check-list">'
                + "".join(
                    f'<span class="check-pill">{_escape(check)}</span>'
                    for check in finding.missing_checks
                )
                + "</div>"
            )
        else:
            checks_html = '<span class="muted">None</span>'

        rows.append(
            "<tr>"
            f'<td><span class="method-pill">{_escape(finding.http_method)}</span></td>'
            f"<td><code>{_escape(finding.route_path)}</code></td>"
            f"<td><code>{_escape(location)}</code></td>"
            f"<td><code>{_escape(finding.handler_symbol)}</code></td>"
            f"<td>{checks_html}</td>"
            "</tr>"
        )

    return (
        '<div class="table-wrap">'
        "<table>"
        "<thead><tr>"
        "<th>Method</th>"
        "<th>Route Path</th>"
        "<th>Location</th>"
        "<th>Handler</th>"
        "<th>Missing Checks</th>"
        "</tr></thead>"
        f"<tbody>{''.join(rows)}</tbody>"
        "</table>"
        "</div>"
    )


def _format_metric_display(value: float | int, precision: int = 2) -> str:
    if isinstance(value, bool):
        return str(int(value))
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float) and math.isfinite(value):
        return f"{value:.{precision}f}"
    return "0"


def render_html_report(
    output: CheckOutput,
    graph_payload: dict[str, object] | None = None,
) -> str:
    """Render a self-contained offline HTML5 verification report for CheckOutput."""
    _ = graph_payload  # Reserved for Days 6-7 Blast-Radius Dependency Graph slot.

    status_upper = str(output.status).upper()
    status_badge_class = "badge-pass" if status_upper == "PASS" else "badge-block"

    metrics = output.metrics
    elapsed_ms = _safe_float(metrics.get("elapsed_ms", 0.0))
    elapsed_display = (
        f"{int(elapsed_ms)} ms"
        if float(elapsed_ms).is_integer()
        else f"{elapsed_ms:.1f} ms"
    )

    metric_cards = (
        ("Violations", str(len(output.violations))),
        ("Route Findings", str(len(output.route_findings))),
        ("Impacted Nodes", str(int(_safe_float(metrics.get("impacted_nodes", 0))))),
        (
            "Max PageRank",
            _format_metric_display(_safe_float(metrics.get("max_pagerank", 0.0)), 3),
        ),
        (
            "Bloat Ratio",
            _format_metric_display(_safe_float(metrics.get("bloat_ratio", 0.0)), 2),
        ),
        (
            "Missing Co-Changes",
            str(int(_safe_float(metrics.get("missing_cochanges", 0)))),
        ),
        (
            "Dynamic Ratio",
            _format_metric_display(
                _safe_float(metrics.get("dynamic_ratio", 1.0), default=1.0), 2
            ),
        ),
    )

    metric_cards_html = "".join(
        '<div class="metric-card">'
        f'<div class="metric-label">{_escape(label)}</div>'
        f'<div class="metric-value">{_escape(val)}</div>'
        "</div>"
        for label, val in metric_cards
    )

    radar_html = _render_risk_radar_svg(metrics)
    violations_html = _render_violations_table(tuple(output.violations))
    route_findings_html = _render_route_findings_table(tuple(output.route_findings))

    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "<head>\n"
        '  <meta charset="utf-8">\n'
        '  <meta name="viewport" content="width=device-width, initial-scale=1.0">\n'
        "  <title>ScopeGuard Verification Report</title>\n"
        f"  <style>\n{_INLINE_CSS}  </style>\n"
        "</head>\n"
        "<body>\n"
        '  <main class="container">\n'
        '    <header class="card">\n'
        '      <div class="header-top">\n'
        '        <div class="title-group">\n'
        "          <h1>ScopeGuard Verification Report</h1>\n"
        '          <p class="subtitle">Offline deterministic change-verification summary</p>\n'
        "        </div>\n"
        '        <div class="pill-row">\n'
        f'          <span class="badge {status_badge_class}" data-testid="status-badge">{_escape(output.status)}</span>\n'
        f'          <span class="meta-pill">mode<strong>{_escape(output.mode_hint)}</strong></span>\n'
        f'          <span class="meta-pill">exit_code<strong>{_escape(output.exit_code)}</strong></span>\n'
        f'          <span class="meta-pill">elapsed<strong>{_escape(elapsed_display)}</strong></span>\n'
        "        </div>\n"
        "      </div>\n"
        f'      <div class="metrics-grid">{metric_cards_html}</div>\n'
        "    </header>\n"
        '    <section class="viz-grid">\n'
        '      <article class="card">\n'
        '        <h2 class="section-title">4-Axis Risk Radar</h2>\n'
        f"        {radar_html}\n"
        "      </article>\n"
        '      <article id="blast-radius-graph-slot" class="card" data-slot="blast-radius-graph">\n'
        '        <h2 class="section-title">Blast-Radius Dependency Graph</h2>\n'
        '        <div class="placeholder-slot">\n'
        "          <strong>Reserved Slot (Days 6–7)</strong>\n"
        "          <span>Interactive 3-hop dependency graph SVG and vanilla JS filters will render here.</span>\n"
        "        </div>\n"
        "      </article>\n"
        "    </section>\n"
        '    <section class="card">\n'
        '      <h2 class="section-title">Violations</h2>\n'
        f"      {violations_html}\n"
        "    </section>\n"
        '    <section class="card">\n'
        '      <h2 class="section-title">Tier 2 Audit Route Findings</h2>\n'
        f"      {route_findings_html}\n"
        "    </section>\n"
        "  </main>\n"
        "</body>\n"
        "</html>\n"
    )


def write_html_report(
    output: CheckOutput,
    destination: Path,
    graph_payload: dict[str, object] | None = None,
) -> Path:
    """Render and write a standalone offline HTML5 report to destination."""
    target = Path(destination)
    target.parent.mkdir(parents=True, exist_ok=True)
    rendered = render_html_report(output, graph_payload=graph_payload)
    target.write_text(rendered, encoding="utf-8")
    return target
