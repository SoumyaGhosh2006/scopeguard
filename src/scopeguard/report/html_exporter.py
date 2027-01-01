"""Standalone offline HTML5 report exporter for ScopeGuard outputs."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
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

_BLAST_VIEWBOX_WIDTH = 760.0
_BLAST_PAD_X = 95.0
_BLAST_TOP_MARGIN = 64.0
_BLAST_BOTTOM_MARGIN = 36.0
_BLAST_MIN_HEIGHT = 300.0
_BLAST_ROW_PITCH = 64.0
_BLAST_NODE_MIN_RADIUS = 10.0
_BLAST_NODE_MAX_RADIUS = 22.0
_BLAST_COLUMN_LABELS = (
    "Modified (Hop 0)",
    "Hop 1",
    "Hop 2",
    "Hop 3",
)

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
[hidden] { display: none !important; }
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
.section-header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  margin-bottom: 12px;
}
.section-header .section-title {
  margin: 0;
}
.filter-bar {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}
.filter-pill {
  cursor: pointer;
  padding: 4px 12px;
  border-radius: 999px;
  border: 1px solid var(--border);
  background: var(--surface-alt);
  color: var(--muted);
  font-size: 0.75rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
}
.filter-pill:hover {
  color: var(--text);
  border-color: #475569;
}
.filter-pill.is-active {
  background: rgba(56, 189, 248, 0.16);
  color: var(--accent);
  border-color: rgba(56, 189, 248, 0.45);
}
.filter-pill[data-severity-filter="BLOCK"].is-active {
  background: var(--block-bg);
  color: var(--block-fg);
  border-color: var(--block-border);
}
.filter-pill[data-severity-filter="WARN"].is-active {
  background: var(--warn-bg);
  color: var(--warn-fg);
  border-color: var(--warn-border);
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
.blast-wrap {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.blast-svg-frame {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface-alt);
  padding: 8px;
  overflow-x: auto;
}
.blast-svg {
  width: 100%;
  min-width: 560px;
  height: auto;
  display: block;
}
.blast-col-guide {
  stroke: #1e293b;
  stroke-width: 1;
  stroke-dasharray: 4 4;
}
.blast-col-title {
  fill: var(--muted);
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
}
.blast-edge {
  fill: none;
  stroke: #64748b;
  stroke-width: 1.6;
}
.blast-edge-dynamic {
  stroke: #94a3b8;
  stroke-dasharray: 5 4;
}
.blast-node {
  cursor: pointer;
  outline: none;
}
.blast-circle {
  stroke-width: 2;
}
.blast-hop-0 {
  fill: rgba(244, 63, 94, 0.25);
  stroke: #fb7185;
}
.blast-hop-1 {
  fill: rgba(245, 158, 11, 0.24);
  stroke: #fbbf24;
}
.blast-hop-2 {
  fill: rgba(56, 189, 248, 0.22);
  stroke: #38bdf8;
}
.blast-hop-3 {
  fill: rgba(16, 185, 129, 0.20);
  stroke: #34d399;
}
.blast-node:hover .blast-circle,
.blast-node:focus-visible .blast-circle,
.blast-node.is-selected .blast-circle {
  stroke: #f8fafc;
  stroke-width: 3;
}
.blast-label {
  fill: var(--text);
  font-size: 11px;
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  pointer-events: none;
}
.node-detail-card {
  background: var(--surface-alt);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px 14px;
}
.node-detail-title {
  color: var(--muted);
  font-size: 0.8rem;
  margin-bottom: 8px;
}
.node-detail-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: 8px;
}
.node-detail-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.node-detail-item span {
  color: var(--muted);
  font-size: 0.7rem;
  text-transform: uppercase;
  letter-spacing: 0.04em;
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


_INLINE_JS = """\
(function () {
  "use strict";

  var filterButtons = document.querySelectorAll("[data-severity-filter]");
  var violationRows = document.querySelectorAll("#violations-table tbody tr[data-severity]");
  var filterEmpty = document.getElementById("violations-filter-empty");

  function applySeverityFilter(level) {
    var visibleCount = 0;
    for (var i = 0; i < filterButtons.length; i++) {
      var btn = filterButtons[i];
      var active = btn.getAttribute("data-severity-filter") === level;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    }
    for (var j = 0; j < violationRows.length; j++) {
      var row = violationRows[j];
      var matches = level === "ALL" || row.getAttribute("data-severity") === level;
      row.hidden = !matches;
      if (matches) {
        visibleCount += 1;
      }
    }
    if (filterEmpty) {
      filterEmpty.hidden = violationRows.length === 0 || visibleCount > 0;
    }
  }

  for (var b = 0; b < filterButtons.length; b++) {
    filterButtons[b].addEventListener("click", function (event) {
      var level = event.currentTarget.getAttribute("data-severity-filter") || "ALL";
      applySeverityFilter(level);
    });
  }

  var graphNodes = document.querySelectorAll(".blast-node[data-symbol]");
  var detailStatus = document.getElementById("blast-detail-status");
  var detailSymbol = document.getElementById("blast-detail-symbol");
  var detailFile = document.getElementById("blast-detail-file");
  var detailHop = document.getElementById("blast-detail-hop");
  var detailPagerank = document.getElementById("blast-detail-pagerank");

  function inspectNode(node) {
    for (var i = 0; i < graphNodes.length; i++) {
      graphNodes[i].classList.remove("is-selected");
    }
    node.classList.add("is-selected");
    var symbol = node.getAttribute("data-symbol") || "unknown";
    var file = node.getAttribute("data-file") || "unknown";
    var hop = node.getAttribute("data-hop") || "0";
    var pagerank = node.getAttribute("data-pagerank") || "0.0000";

    if (detailStatus) {
      detailStatus.textContent = "Inspecting selected graph node:";
    }
    if (detailSymbol) {
      detailSymbol.textContent = symbol;
    }
    if (detailFile) {
      detailFile.textContent = file;
    }
    if (detailHop) {
      detailHop.textContent = hop === "0" ? "0 (Modified Seed)" : hop;
    }
    if (detailPagerank) {
      detailPagerank.textContent = pagerank;
    }
  }

  for (var n = 0; n < graphNodes.length; n++) {
    graphNodes[n].addEventListener("click", function (event) {
      inspectNode(event.currentTarget);
    });
    graphNodes[n].addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        inspectNode(event.currentTarget);
      }
    });
  }
})();
"""


@dataclass(frozen=True)
class _BlastNode:
    symbol_id: str
    file_path: str
    hop: int
    pagerank: float


@dataclass(frozen=True)
class _BlastEdge:
    source_id: str
    target_id: str
    confidence: float
    kind: str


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


def _short_symbol_label(symbol_id: str, max_len: int = 22) -> str:
    """Extract a compact display label for SVG nodes while preserving full symbol_id in data-*."""
    tail = symbol_id.split("::")[-1] if "::" in symbol_id else symbol_id
    label = tail.strip() or symbol_id
    if len(label) <= max_len:
        return label
    return f"{label[: max_len - 3]}..."


def _coerce_blast_node(raw: object, default_hop: int) -> _BlastNode | None:
    """Normalize a raw blast-radius node mapping into a deterministic _BlastNode."""
    if not isinstance(raw, Mapping):
        return None
    symbol_id = str(
        raw.get("symbol_id") or raw.get("id") or raw.get("symbol") or ""
    ).strip()
    if not symbol_id:
        return None

    raw_file = str(raw.get("file_path") or "")
    if not raw_file and "::" in symbol_id:
        raw_file = symbol_id.split("::", maxsplit=1)[0]
    file_path = _display_path(raw_file)

    hop_raw = int(_safe_float(raw.get("hop", default_hop), default=float(default_hop)))
    hop = max(0, min(3, hop_raw))
    pagerank = max(0.0, _safe_float(raw.get("pagerank", 0.0), default=0.0))
    return _BlastNode(
        symbol_id=symbol_id,
        file_path=file_path,
        hop=hop,
        pagerank=pagerank,
    )


def _extract_blast_graph(
    graph_payload: dict[str, object] | None,
) -> tuple[list[_BlastNode], list[_BlastEdge]]:
    """Extract deduplicated nodes and directed edges from graph_payload."""
    if not isinstance(graph_payload, Mapping) or not graph_payload:
        return [], []

    node_map: dict[str, _BlastNode] = {}

    def _merge_nodes(items: object, default_hop: int) -> None:
        if not isinstance(items, (list, tuple)):
            return
        for item in items:
            node = _coerce_blast_node(item, default_hop=default_hop)
            if node is None:
                continue
            existing = node_map.get(node.symbol_id)
            if existing is None:
                node_map[node.symbol_id] = node
            elif node.hop < existing.hop or (
                node.hop == existing.hop and node.pagerank > existing.pagerank
            ):
                node_map[node.symbol_id] = node

    for key in ("seed_nodes", "modified_nodes", "seeds"):
        _merge_nodes(graph_payload.get(key), default_hop=0)
    for key in ("impacted_nodes", "caller_nodes", "callers", "nodes"):
        _merge_nodes(graph_payload.get(key), default_hop=1)

    raw_edges = graph_payload.get("edges")
    edges: list[_BlastEdge] = []
    seen_edges: set[tuple[str, str, str]] = set()
    if isinstance(raw_edges, (list, tuple)):
        for item in raw_edges:
            if isinstance(item, Mapping):
                src = str(
                    item.get("source")
                    or item.get("source_id")
                    or item.get("from")
                    or ""
                ).strip()
                dst = str(
                    item.get("target")
                    or item.get("target_id")
                    or item.get("to")
                    or ""
                ).strip()
                confidence = _clamp01(_safe_float(item.get("confidence", 1.0), 1.0))
                kind = str(item.get("kind") or "calls").strip() or "calls"
            elif isinstance(item, (list, tuple)) and len(item) >= 2:
                src = str(item[0]).strip()
                dst = str(item[1]).strip()
                confidence = 1.0
                kind = "calls"
            else:
                continue

            if not src or not dst or src == dst:
                continue
            if src not in node_map or dst not in node_map:
                continue
            edge_key = (src, dst, kind)
            if edge_key in seen_edges:
                continue
            seen_edges.add(edge_key)
            edges.append(
                _BlastEdge(
                    source_id=src,
                    target_id=dst,
                    confidence=confidence,
                    kind=kind,
                )
            )

    return list(node_map.values()), edges


def _blast_node_radius(pagerank: float, max_pagerank: float) -> float:
    """Scale circle radius smoothly in [10, 22] by normalized PageRank score."""
    if max_pagerank <= 0.0:
        return _BLAST_NODE_MIN_RADIUS
    ratio = _clamp01(pagerank / max_pagerank)
    return _BLAST_NODE_MIN_RADIUS + (
        _BLAST_NODE_MAX_RADIUS - _BLAST_NODE_MIN_RADIUS
    ) * math.sqrt(ratio)


def _render_blast_radius_svg(graph_payload: dict[str, object] | None) -> str:
    """Render a deterministic 4-column (hop 0..3) Blast-Radius Dependency Graph SVG."""
    nodes, edges = _extract_blast_graph(graph_payload)
    if not nodes or not any(node.hop >= 1 for node in nodes):
        return (
            '<div class="empty-state" data-testid="blast-empty-state">'
            "Zero downstream callers impacted (0 nodes across hops 1–3)."
            "</div>"
        )

    columns: dict[int, list[_BlastNode]] = {0: [], 1: [], 2: [], 3: []}
    for node in nodes:
        columns[node.hop].append(node)
    for hop in columns:
        columns[hop].sort(key=lambda n: (-n.pagerank, n.file_path, n.symbol_id))

    max_col_count = max(len(columns[hop]) for hop in range(4))
    viewbox_height = max(
        _BLAST_MIN_HEIGHT,
        _BLAST_TOP_MARGIN
        + _BLAST_BOTTOM_MARGIN
        + max(1, max_col_count) * _BLAST_ROW_PITCH,
    )
    usable_y = viewbox_height - _BLAST_TOP_MARGIN - _BLAST_BOTTOM_MARGIN
    col_step = (_BLAST_VIEWBOX_WIDTH - 2.0 * _BLAST_PAD_X) / 3.0
    max_pagerank = max((n.pagerank for n in nodes), default=0.0)

    positions: dict[str, tuple[float, float, float]] = {}
    column_guides: list[str] = []
    for hop in range(4):
        cx = _BLAST_PAD_X + hop * col_step
        column_guides.append(
            f'<line class="blast-col-guide" x1="{cx:.2f}" y1="{_BLAST_TOP_MARGIN - 16.0:.2f}" '
            f'x2="{cx:.2f}" y2="{viewbox_height - 14.0:.2f}" />'
            f'<text class="blast-col-title" x="{cx:.2f}" y="26.00" '
            f'text-anchor="middle">{_escape(_BLAST_COLUMN_LABELS[hop])}</text>'
        )

        col_nodes = columns[hop]
        if not col_nodes:
            continue
        step_y = usable_y / len(col_nodes)
        for idx, node in enumerate(col_nodes):
            cy = _BLAST_TOP_MARGIN + (idx + 0.5) * step_y
            radius = _blast_node_radius(node.pagerank, max_pagerank)
            positions[node.symbol_id] = (cx, cy, radius)

    edge_elements: list[str] = []
    for edge in sorted(edges, key=lambda e: (e.source_id, e.target_id, e.kind)):
        src_pos = positions.get(edge.source_id)
        dst_pos = positions.get(edge.target_id)
        if src_pos is None or dst_pos is None:
            continue
        x1, y1, r1 = src_pos
        x2, y2, r2 = dst_pos
        dx = x2 - x1
        dy = y2 - y1
        dist = math.hypot(dx, dy)
        if dist <= (r1 + r2 + 6.0):
            continue

        if abs(dx) < 1.0:
            sign_y = 1.0 if dy >= 0.0 else -1.0
            sx = x1 + r1 * 0.7
            sy = y1 + sign_y * (r1 * 0.7)
            tx = x2 + r2 * 0.7
            ty = y2 - sign_y * (r2 * 0.7 + 4.0)
            ctrl_x = x1 + 42.0
            ctrl_y = (sy + ty) / 2.0
            path_d = (
                f"M {sx:.2f},{sy:.2f} Q {ctrl_x:.2f},{ctrl_y:.2f} {tx:.2f},{ty:.2f}"
            )
        else:
            ux = dx / dist
            uy = dy / dist
            sx = x1 + ux * (r1 + 2.0)
            sy = y1 + uy * (r1 + 2.0)
            tx = x2 - ux * (r2 + 5.0)
            ty = y2 - uy * (r2 + 5.0)
            mid_x = (sx + tx) / 2.0
            path_d = (
                f"M {sx:.2f},{sy:.2f} C {mid_x:.2f},{sy:.2f} "
                f"{mid_x:.2f},{ty:.2f} {tx:.2f},{ty:.2f}"
            )

        edge_class = (
            "blast-edge blast-edge-dynamic" if edge.confidence < 0.5 else "blast-edge"
        )
        edge_elements.append(
            f'<path class="{edge_class}" d="{path_d}" '
            f'data-source="{_escape(edge.source_id)}" '
            f'data-target="{_escape(edge.target_id)}" '
            'marker-end="url(#blast-arrow)" />'
        )

    node_elements: list[str] = []
    for hop in range(4):
        for node in columns[hop]:
            cx, cy, radius = positions[node.symbol_id]
            short_label = _short_symbol_label(node.symbol_id)
            label_y = cy + radius + 14.0
            node_elements.append(
                f'<g class="blast-node" tabindex="0" role="button" '
                f'aria-label="{_escape(node.symbol_id)}" '
                f'data-symbol="{_escape(node.symbol_id)}" '
                f'data-file="{_escape(node.file_path)}" '
                f'data-hop="{node.hop}" '
                f'data-pagerank="{node.pagerank:.4f}">'
                f'<title>{_escape(node.symbol_id)}</title>'
                f'<circle class="blast-circle blast-hop-{node.hop}" '
                f'cx="{cx:.2f}" cy="{cy:.2f}" r="{radius:.2f}" />'
                f'<text class="blast-label" x="{cx:.2f}" y="{label_y:.2f}" '
                f'text-anchor="middle">{_escape(short_label)}</text>'
                "</g>"
            )

    svg = (
        f'<svg class="blast-svg" viewBox="0 0 {_BLAST_VIEWBOX_WIDTH:.0f} {viewbox_height:.0f}" '
        'role="img" aria-label="Blast-Radius Dependency Graph">'
        "<defs>"
        '<marker id="blast-arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        '<path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="#64748b" />'
        "</marker>"
        "</defs>"
        + "".join(column_guides)
        + "".join(edge_elements)
        + "".join(node_elements)
        + "</svg>"
    )
    return f'<div class="blast-svg-frame">{svg}</div>'


def _severity_badge_class(severity: str) -> str:
    return "badge-block" if severity.upper() == "BLOCK" else "badge-warn"


def _render_violations_table(violations: tuple[Violation, ...]) -> str:
    """Render all Violation records into an escaped HTML5 table."""
    if not violations:
        return '<div class="empty-state">No violations detected in this run.</div>'

    rows: list[str] = []
    for violation in violations:
        sev_class = _severity_badge_class(violation.severity)
        sev_upper = str(violation.severity).upper()
        location = f"{_display_path(violation.file_path)}:{violation.line}"
        rows.append(
            f'<tr data-severity="{_escape(sev_upper)}">'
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
        '<table id="violations-table">'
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
    blast_graph_html = _render_blast_radius_svg(graph_payload)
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
        '        <div class="blast-wrap">\n'
        f"          {blast_graph_html}\n"
        '          <div id="blast-node-detail" class="node-detail-card" data-testid="blast-node-detail">\n'
        '            <div id="blast-detail-status" class="node-detail-title">Click any graph node to inspect its symbol, file path, hop distance, and PageRank score.</div>\n'
        '            <div class="node-detail-grid">\n'
        '              <div class="node-detail-item"><span>Symbol</span><code id="blast-detail-symbol">—</code></div>\n'
        '              <div class="node-detail-item"><span>File</span><code id="blast-detail-file">—</code></div>\n'
        '              <div class="node-detail-item"><span>Hop</span><code id="blast-detail-hop">—</code></div>\n'
        '              <div class="node-detail-item"><span>PageRank</span><code id="blast-detail-pagerank">—</code></div>\n'
        "            </div>\n"
        "          </div>\n"
        "        </div>\n"
        "      </article>\n"
        "    </section>\n"
        '    <section class="card">\n'
        '      <div class="section-header">\n'
        '        <h2 class="section-title">Violations</h2>\n'
        '        <div class="filter-bar" role="group" aria-label="Filter violations by severity">\n'
        '          <button type="button" class="filter-pill is-active" data-severity-filter="ALL" aria-pressed="true">ALL</button>\n'
        '          <button type="button" class="filter-pill" data-severity-filter="BLOCK" aria-pressed="false">BLOCK</button>\n'
        '          <button type="button" class="filter-pill" data-severity-filter="WARN" aria-pressed="false">WARN</button>\n'
        "        </div>\n"
        "      </div>\n"
        f"      {violations_html}\n"
        '      <div id="violations-filter-empty" class="empty-state" hidden>No violations match the selected severity filter.</div>\n'
        "    </section>\n"
        '    <section class="card">\n'
        '      <h2 class="section-title">Tier 2 Audit Route Findings</h2>\n'
        f"      {route_findings_html}\n"
        "    </section>\n"
        "  </main>\n"
        "  <script>\n"
        f"{_INLINE_JS}  </script>\n"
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
