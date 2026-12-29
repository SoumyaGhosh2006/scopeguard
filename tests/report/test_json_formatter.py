"""Unit tests for the deterministic machine JSON formatter."""

from __future__ import annotations

import json
import re

from scopeguard.ir import (
    SG_AUDIT_ROUTE_SURFACE,
    SG_BLAST_RADIUS,
    SG_GUARD_DEL,
    AuditRouteFinding,
    CheckOutput,
    ReporterProtocol,
    Violation,
)
from scopeguard.report.json_formatter import (
    JsonReporter,
    check_output_to_dict,
    format_check_output_json,
)

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
FORBIDDEN_DECORATION_CHARS = ("✅", "❌", "⚠️", "🚀", "✓", "✗")


def _assert_clean_machine_output(rendered: str) -> None:
    assert not ANSI_ESCAPE_RE.search(rendered)
    for char in FORBIDDEN_DECORATION_CHARS:
        assert char not in rendered


def test_pass_output_with_empty_violations() -> None:
    output = CheckOutput(
        status="PASS",
        exit_code=0,
        mode_hint="preventive",
        violations=[],
        route_findings=[],
        metrics={"latency_ms": 42, "files_checked": 3},
    )

    rendered = format_check_output_json(output)
    _assert_clean_machine_output(rendered)
    assert "\n" not in rendered

    parsed = json.loads(rendered)
    assert parsed == {
        "exit_code": 0,
        "metrics": {"files_checked": 3, "latency_ms": 42},
        "mode_hint": "preventive",
        "route_findings": [],
        "status": "PASS",
        "violations": [],
    }


def test_block_output_with_multiple_violations_and_posix_paths() -> None:
    output = CheckOutput(
        status="BLOCK",
        exit_code=2,
        mode_hint="cleanup",
        violations=[
            Violation(
                rule_id=SG_GUARD_DEL,
                severity="BLOCK",
                file_path=r"src\auth\login.py",
                line=27,
                symbol="authenticate",
                message="Deleted protective null check on user token.",
                suggested_action="Restore the None check before decoding token.",
            ),
            Violation(
                rule_id=SG_BLAST_RADIUS,
                severity="WARN",
                file_path="./src/db/session.py",
                line=14,
                symbol="get_session",
                message="High downstream caller impact across 4 modules.",
                suggested_action="Keep signature backward-compatible.",
            ),
        ],
        metrics={"blast_radius_score": 0.85, "violation_count": 2},
    )

    rendered = format_check_output_json(output, pretty=True)
    _assert_clean_machine_output(rendered)

    parsed = json.loads(rendered)
    assert parsed["status"] == "BLOCK"
    assert parsed["exit_code"] == 2
    assert parsed["mode_hint"] == "cleanup"
    assert len(parsed["violations"]) == 2
    assert parsed["violations"][0]["file_path"] == "src/auth/login.py"
    assert parsed["violations"][1]["file_path"] == "src/db/session.py"
    assert parsed["metrics"] == {"blast_radius_score": 0.85, "violation_count": 2}


def test_audit_output_with_route_findings() -> None:
    output = CheckOutput(
        status="BLOCK",
        exit_code=2,
        mode_hint="cleanup",
        violations=[
            Violation(
                rule_id=SG_AUDIT_ROUTE_SURFACE,
                severity="BLOCK",
                file_path=r"src\api\users.ts",
                line=18,
                symbol="deleteUser",
                message="Route handler lacks authentication and validation checks.",
                suggested_action="Add auth middleware and request schema validation.",
            ),
        ],
        route_findings=[
            AuditRouteFinding(
                file_path=r"src\api\users.ts",
                line=18,
                http_method="DELETE",
                route_path="/api/users/:id",
                handler_symbol="deleteUser",
                missing_checks=("auth_check", "validation"),
            )
        ],
        metrics={"routes_scanned": 5},
    )

    as_dict = check_output_to_dict(output)
    assert as_dict["route_findings"] == [
        {
            "file_path": "src/api/users.ts",
            "line": 18,
            "http_method": "DELETE",
            "route_path": "/api/users/:id",
            "handler_symbol": "deleteUser",
            "missing_checks": ["auth_check", "validation"],
        }
    ]

    rendered = format_check_output_json(output)
    _assert_clean_machine_output(rendered)
    parsed = json.loads(rendered)
    assert parsed["route_findings"][0]["missing_checks"] == ["auth_check", "validation"]
    assert parsed["route_findings"][0]["file_path"] == "src/api/users.ts"


def test_determinism_and_reporter_protocol() -> None:
    output = CheckOutput(
        status="PASS",
        exit_code=0,
        mode_hint="preventive",
        metrics={"z_metric": 1, "a_metric": 2.5},
    )

    first = format_check_output_json(output)
    second = format_check_output_json(output)
    assert first == second
    assert first.index('"a_metric"') < first.index('"z_metric"')

    reporter: ReporterProtocol = JsonReporter()
    assert reporter.format_output(output) == first
