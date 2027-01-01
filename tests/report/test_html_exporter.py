"""Unit tests for the standalone offline HTML5 report exporter."""

from __future__ import annotations

import re
from pathlib import Path

from scopeguard.ir import (
    SG_AUDIT_ROUTE_SURFACE,
    SG_BLAST_RADIUS,
    SG_GUARD_DEL,
    AuditRouteFinding,
    CheckOutput,
    Violation,
)
from scopeguard.report.html_exporter import (
    _escape,
    _render_blast_radius_svg,
    _render_risk_radar_svg,
    _render_route_findings_table,
    _render_violations_table,
    render_html_report,
    write_html_report,
)


def _extract_radar_polygon_points(svg_html: str) -> list[tuple[float, float]]:
    match = re.search(r'<polygon class="radar-data" points="([^"]+)"', svg_html)
    assert match is not None, "Expected <polygon class=\"radar-data\" ...> in SVG."
    coords: list[tuple[float, float]] = []
    for pair in match.group(1).strip().split():
        x_str, y_str = pair.split(",", maxsplit=1)
        coords.append((float(x_str), float(y_str)))
    return coords


def test_pass_report_html5_structure_and_offline_guarantees() -> None:
    output = CheckOutput(
        status="PASS",
        exit_code=0,
        mode_hint="preventive",
        violations=[],
        route_findings=[],
        metrics={"elapsed_ms": 18, "impacted_nodes": 0, "bloat_ratio": 0.0},
    )

    rendered = render_html_report(output)
    lowered = rendered.lower()

    assert rendered.startswith("<!DOCTYPE html>")
    assert '<html lang="en">' in rendered
    assert "</html>" in rendered
    assert "<style>" in rendered
    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "<script" in rendered
    assert "innerhtml" not in lowered
    assert "<link " not in lowered
    assert "textContent" in rendered
    assert 'data-severity-filter="ALL"' in rendered
    assert 'data-severity-filter="BLOCK"' in rendered
    assert 'data-severity-filter="WARN"' in rendered
    assert 'id="blast-node-detail"' in rendered

    assert "PASS" in rendered
    assert "badge-pass" in rendered
    assert "preventive" in rendered
    assert "18 ms" in rendered
    assert 'id="blast-radius-graph-slot"' in rendered
    assert "<svg " in rendered
    assert "<polygon " in rendered
    assert "No violations detected in this run." in rendered
    assert "No Tier 2 audit route findings recorded." in rendered


def test_block_report_renders_violations_and_route_findings() -> None:
    output = CheckOutput(
        status="BLOCK",
        exit_code=2,
        mode_hint="cleanup",
        violations=[
            Violation(
                rule_id=SG_GUARD_DEL,
                severity="BLOCK",
                file_path=r"src\auth\session.py",
                line=42,
                symbol="verify_token",
                message="Removed null check before decoding JWT.",
                suggested_action="Restore the None guard on token.",
            ),
            Violation(
                rule_id=SG_BLAST_RADIUS,
                severity="WARN",
                file_path="./src/db/pool.py",
                line=15,
                symbol="acquire_conn",
                message="Change affects 6 downstream callers.",
                suggested_action="Preserve existing default parameters.",
            ),
        ],
        route_findings=[
            AuditRouteFinding(
                file_path=r"src\api\orders.ts",
                line=29,
                http_method="DELETE",
                route_path="/api/orders/:id",
                handler_symbol="deleteOrder",
                missing_checks=("auth", "ownership_check"),
            )
        ],
        metrics={
            "elapsed_ms": 142.5,
            "impacted_nodes": 6,
            "max_pagerank": 0.245,
            "bloat_ratio": 0.4,
            "missing_cochanges": 2,
            "dynamic_ratio": 0.8,
        },
    )

    rendered = render_html_report(output)

    assert "BLOCK" in rendered
    assert "badge-block" in rendered
    assert "cleanup" in rendered
    assert "142.5 ms" in rendered
    assert "0.245" in rendered
    assert SG_GUARD_DEL in rendered
    assert "src/auth/session.py:42" in rendered
    assert "src/db/pool.py:15" in rendered
    assert "src/api/orders.ts:29" in rendered
    assert "/api/orders/:id" in rendered
    assert "deleteOrder" in rendered
    assert "ownership_check" in rendered


def test_risk_radar_svg_deterministic_coordinates_and_clamping() -> None:
    mid_svg = _render_risk_radar_svg(
        {
            "impacted_nodes": 5,  # 5 / 10 = 0.5
            "bloat_ratio": 0.5,
            "missing_cochanges": 2.5,  # 2.5 / 5 = 0.5
            "dynamic_ratio": 0.5,  # 1.0 - 0.5 = 0.5
        }
    )
    assert mid_svg == _render_risk_radar_svg(
        {
            "impacted_nodes": 5,
            "bloat_ratio": 0.5,
            "missing_cochanges": 2.5,
            "dynamic_ratio": 0.5,
        }
    )
    for label in ("Impact Radius", "Bloat Ratio", "Co-Change Gaps", "Dynamic Uncertainty"):
        assert label in mid_svg

    points = _extract_radar_polygon_points(mid_svg)
    assert points == [
        (250.0, 120.0),  # Top: cx=250, cy=170 - 50
        (300.0, 170.0),  # Right: cx=250 + 50, cy=170
        (250.0, 220.0),  # Bottom: cx=250, cy=170 + 50
        (200.0, 170.0),  # Left: cx=250 - 50, cy=170
    ]

    clamped_svg = _render_risk_radar_svg(
        {
            "impacted_nodes": 999,  # clamps to 1.0
            "bloat_ratio": 4.2,  # clamps to 1.0
            "missing_cochanges": -5,  # clamps to 0.0
            "dynamic_ratio": 2.5,  # 1 - 2.5 clamps to 0.0
        }
    )
    clamped_points = _extract_radar_polygon_points(clamped_svg)
    assert clamped_points == [
        (250.0, 70.0),   # Top: 1.0
        (350.0, 170.0),  # Right: 1.0
        (250.0, 170.0),  # Bottom: 0.0
        (250.0, 170.0),  # Left: 0.0
    ]

    nan_svg = _render_risk_radar_svg(
        {
            "impacted_nodes": float("nan"),
            "bloat_ratio": float("inf"),
            "missing_cochanges": 0,
            "dynamic_ratio": float("nan"),
        }
    )
    assert _extract_radar_polygon_points(nan_svg) == [
        (250.0, 170.0),
        (250.0, 170.0),
        (250.0, 170.0),
        (250.0, 170.0),
    ]


def test_html_escape_protects_against_xss_in_paths_and_actions() -> None:
    xss_payload = "<script>alert(1)</script>"
    attr_payload = '" onmouseover="alert(1)'
    escaped_xss = "&lt;script&gt;alert(1)&lt;/script&gt;"
    escaped_attr = "&quot; onmouseover=&quot;alert(1)"

    assert _escape(xss_payload) == escaped_xss
    assert _escape(attr_payload) == escaped_attr

    violation = Violation(
        rule_id=SG_AUDIT_ROUTE_SURFACE,
        severity="BLOCK",
        file_path=f"src/routes/{xss_payload}.py",
        line=10,
        symbol=f"fn_{xss_payload}",
        message=f"Unsafe input {attr_payload}",
        suggested_action=f"Remove {xss_payload} immediately",
    )
    finding = AuditRouteFinding(
        file_path=f"src/api/{xss_payload}.ts",
        line=22,
        http_method="POST",
        route_path=f"/api/{xss_payload}",
        handler_symbol=f"handle{attr_payload}",
        missing_checks=(xss_payload,),
    )
    output = CheckOutput(
        status="BLOCK",
        exit_code=2,
        mode_hint="cleanup",
        violations=[violation],
        route_findings=[finding],
        metrics={"elapsed_ms": 12},
    )

    rendered = render_html_report(output, graph_payload={"unused": xss_payload})

    assert xss_payload not in rendered
    assert 'onmouseover="alert(1)' not in rendered
    assert escaped_xss in rendered
    assert escaped_attr in rendered

    v_table = _render_violations_table((violation,))
    r_table = _render_route_findings_table((finding,))
    assert xss_payload not in v_table
    assert xss_payload not in r_table
    assert escaped_xss in v_table
    assert escaped_xss in r_table


def test_write_html_report_writes_utf8_file(tmp_path: Path) -> None:
    output = CheckOutput(
        status="PASS",
        exit_code=0,
        mode_hint="preventive",
        metrics={"elapsed_ms": 9},
    )
    destination = tmp_path / "nested" / "report.html"

    written_path = write_html_report(output, destination)

    assert written_path == destination
    assert destination.is_file()
    assert destination.read_text(encoding="utf-8") == render_html_report(output)


def _extract_circle_positions(svg_html: str) -> list[tuple[float, float, float]]:
    pattern = re.compile(
        r'<circle class="blast-circle[^"]*" cx="([^"]+)" cy="([^"]+)" r="([^"]+)"'
    )
    return [(float(cx), float(cy), float(r)) for cx, cy, r in pattern.findall(svg_html)]


def test_blast_radius_svg_multi_hop_layout_scaling_and_escaping() -> None:
    xss_sym = "src/auth/<script>alert(1)</script>.py::verify_token"
    payload: dict[str, object] = {
        "seed_nodes": [
            {
                "symbol_id": xss_sym,
                "file_path": r"src\auth\<script>alert(1)</script>.py",
                "hop": 0,
                "pagerank": 0.40,
            }
        ],
        "impacted_nodes": [
            {
                "symbol_id": "src/api/login.py::handle_login",
                "file_path": "src/api/login.py",
                "hop": 1,
                "pagerank": 0.25,
            },
            {
                "symbol_id": "src/api/refresh.py::refresh_session",
                "file_path": "src/api/refresh.py",
                "hop": 1,
                "pagerank": 0.05,
            },
            {
                "symbol_id": "src/routes/users.py::get_profile",
                "file_path": "src/routes/users.py",
                "hop": 2,
                "pagerank": 0.15,
            },
            {
                "symbol_id": "src/app/main.py::dispatch_request",
                "file_path": "src/app/main.py",
                "hop": 3,
                "pagerank": 0.10,
            },
        ],
        "edges": [
            {
                "source": xss_sym,
                "target": "src/api/login.py::handle_login",
                "confidence": 1.0,
            },
            {
                "source": xss_sym,
                "target": "src/api/refresh.py::refresh_session",
                "confidence": 0.3,
            },
            {
                "source": "src/api/login.py::handle_login",
                "target": "src/routes/users.py::get_profile",
                "confidence": 1.0,
            },
            {
                "source": "src/routes/users.py::get_profile",
                "target": "src/app/main.py::dispatch_request",
                "confidence": 1.0,
            },
        ],
    }

    svg_html = _render_blast_radius_svg(payload)
    assert svg_html == _render_blast_radius_svg(payload)
    assert "<svg " in svg_html
    assert "<defs>" in svg_html
    assert '<marker id="blast-arrow"' in svg_html
    assert 'marker-end="url(#blast-arrow)"' in svg_html
    assert "<path " in svg_html
    assert "blast-edge-dynamic" in svg_html

    # Escaped node label and data-* attributes (no raw script tags)
    assert "<script>alert(1)</script>" not in svg_html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in svg_html
    assert 'data-hop="0"' in svg_html
    assert 'data-hop="1"' in svg_html
    assert 'data-hop="2"' in svg_html
    assert 'data-hop="3"' in svg_html
    assert "src/auth/&lt;script&gt;alert(1)&lt;/script&gt;.py" in svg_html

    # Verify deterministic hop column x-coordinates (95, 285, 475, 665) and radius scaling
    circles = _extract_circle_positions(svg_html)
    assert len(circles) == 5
    xs = {cx for cx, _, _ in circles}
    assert xs == {95.0, 285.0, 475.0, 665.0}

    radii = [r for _, _, r in circles]
    assert max(radii) == 22.0
    assert min(radii) >= 10.0
    assert circles[0][2] > circles[1][2] > circles[2][2]  # 0.40 > 0.25 > 0.05


def test_blast_radius_svg_dense_column_avoids_overlap() -> None:
    callers = [
        {
            "symbol_id": f"src/mod_{i}.py::caller_{i}",
            "file_path": f"src/mod_{i}.py",
            "hop": 1,
            "pagerank": 0.05 + i * 0.01,
        }
        for i in range(8)
    ]
    payload: dict[str, object] = {
        "seed_nodes": [
            {
                "symbol_id": "src/core.py::target_fn",
                "file_path": "src/core.py",
                "hop": 0,
                "pagerank": 0.50,
            }
        ],
        "impacted_nodes": callers,
        "edges": [
            {"source": "src/core.py::target_fn", "target": c["symbol_id"]}
            for c in callers
        ],
    }

    svg_html = _render_blast_radius_svg(payload)
    hop1_ys = sorted(cy for cx, cy, _ in _extract_circle_positions(svg_html) if cx == 285.0)
    assert len(hop1_ys) == 8
    min_gap = min(b - a for a, b in zip(hop1_ys, hop1_ys[1:]))
    assert min_gap >= 64.0


def test_blast_radius_svg_empty_and_zero_caller_fallbacks() -> None:
    for empty_payload in (
        None,
        {},
        {"seed_nodes": [], "impacted_nodes": [], "edges": []},
        {
            "seed_nodes": [
                {
                    "symbol_id": "src/core.py::leaf_fn",
                    "file_path": "src/core.py",
                    "hop": 0,
                    "pagerank": 0.1,
                }
            ],
            "impacted_nodes": [],
            "edges": [],
        },
    ):
        rendered_slot = _render_blast_radius_svg(empty_payload)
        assert "<svg" not in rendered_slot
        assert "Zero downstream callers impacted" in rendered_slot


def test_full_html_report_includes_filters_and_inspector_without_innerhtml() -> None:
    output = CheckOutput(
        status="BLOCK",
        exit_code=2,
        mode_hint="cleanup",
        violations=[
            Violation(
                rule_id=SG_GUARD_DEL,
                severity="BLOCK",
                file_path="src/auth/jwt.py",
                line=12,
                symbol="verify",
                message="Guard removed.",
                suggested_action="Restore guard.",
            ),
            Violation(
                rule_id=SG_BLAST_RADIUS,
                severity="WARN",
                file_path="src/auth/jwt.py",
                line=20,
                symbol="decode",
                message="Multiple callers affected.",
                suggested_action="Check callers.",
            ),
        ],
        metrics={"elapsed_ms": 22, "impacted_nodes": 2, "max_pagerank": 0.3},
    )
    graph_payload: dict[str, object] = {
        "seed_nodes": [
            {
                "symbol_id": "src/auth/jwt.py::verify",
                "file_path": "src/auth/jwt.py",
                "hop": 0,
                "pagerank": 0.30,
            }
        ],
        "impacted_nodes": [
            {
                "symbol_id": "src/api/session.py::login",
                "file_path": "src/api/session.py",
                "hop": 1,
                "pagerank": 0.18,
            },
            {
                "symbol_id": "src/api/routes.py::auth_middleware",
                "file_path": "src/api/routes.py",
                "hop": 2,
                "pagerank": 0.12,
            },
        ],
        "edges": [
            {
                "source": "src/auth/jwt.py::verify",
                "target": "src/api/session.py::login",
            },
            {
                "source": "src/api/session.py::login",
                "target": "src/api/routes.py::auth_middleware",
            },
        ],
    }

    rendered = render_html_report(output, graph_payload=graph_payload)
    lowered = rendered.lower()

    assert "http://" not in lowered
    assert "https://" not in lowered
    assert "innerhtml" not in lowered
    assert "textContent" in rendered
    assert 'data-severity-filter="ALL"' in rendered
    assert 'data-severity-filter="BLOCK"' in rendered
    assert 'data-severity-filter="WARN"' in rendered
    assert 'data-severity="BLOCK"' in rendered
    assert 'data-severity="WARN"' in rendered
    assert 'id="blast-node-detail"' in rendered
    assert 'id="blast-detail-symbol"' in rendered
    assert 'id="blast-detail-file"' in rendered
    assert 'id="blast-detail-hop"' in rendered
    assert 'id="blast-detail-pagerank"' in rendered
    assert '<marker id="blast-arrow"' in rendered
