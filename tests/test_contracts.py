"""Unit tests for frozen Unified IR contracts, rule IDs, paths, and protocols."""

from __future__ import annotations

import json
from dataclasses import FrozenInstanceError, asdict
from pathlib import Path

import pytest

from scopeguard.ir import (
    RULE_REGISTRY,
    SG_ASSERT_DEL,
    SG_ASSERT_SKIP,
    SG_AUDIT_CORS_DEBUG,
    SG_AUDIT_ENV_IGNORE,
    SG_AUDIT_JWT_COOKIE,
    SG_AUDIT_MASS_ASSIGN,
    SG_AUDIT_PROTO_POLLUTION,
    SG_AUDIT_ROUTE_SURFACE,
    SG_AUDIT_SECRET,
    SG_AUDIT_SQLI,
    SG_AUDIT_UNPINNED_DEP,
    SG_AUDIT_WEAK_RAND,
    SG_AUDIT_XSS_EVAL,
    SG_BLOAT_COMPLEXITY,
    SG_BLAST_RADIUS,
    SG_COCHANGE_MISS,
    SG_DEAD_HELPER,
    SG_GUARD_DEL,
    SG_PUBLIC_SIG_CHANGE,
    SG_SCOPE_DRIFT,
    SG_SCOPE_POLICY,
    SG_SUPPRESS_ADD,
    AssertionNode,
    AuditRouteFinding,
    CacheStoreProtocol,
    ChangedFile,
    CheckOutput,
    FileIR,
    GraphEngineProtocol,
    GuardNode,
    HistoryMinerProtocol,
    ParserProtocol,
    ReferenceEdge,
    ReporterProtocol,
    RuleSpec,
    SymbolNode,
    VerifierProtocol,
    Violation,
    normalize_repo_path,
)

EXPECTED_RULE_IDS = [
    SG_ASSERT_DEL,
    SG_ASSERT_SKIP,
    SG_GUARD_DEL,
    SG_SUPPRESS_ADD,
    SG_DEAD_HELPER,
    SG_BLOAT_COMPLEXITY,
    SG_SCOPE_POLICY,
    SG_SCOPE_DRIFT,
    SG_PUBLIC_SIG_CHANGE,
    SG_BLAST_RADIUS,
    SG_COCHANGE_MISS,
    SG_AUDIT_SECRET,
    SG_AUDIT_ENV_IGNORE,
    SG_AUDIT_SQLI,
    SG_AUDIT_XSS_EVAL,
    SG_AUDIT_PROTO_POLLUTION,
    SG_AUDIT_JWT_COOKIE,
    SG_AUDIT_WEAK_RAND,
    SG_AUDIT_MASS_ASSIGN,
    SG_AUDIT_CORS_DEBUG,
    SG_AUDIT_UNPINNED_DEP,
    SG_AUDIT_ROUTE_SURFACE,
]


def _make_sample_objects() -> dict[str, tuple[object, str, object]]:
    sym = SymbolNode(
        id="src/app.py::module::login",
        name="login",
        kind="function",
        file_path="src/app.py",
        start_line=1,
        end_line=10,
        loc=10,
        max_nesting=1,
        is_public=True,
        signature_hash="abc123",
    )
    edge = ReferenceEdge(
        source_id="src/app.py::module::handler",
        target_id=sym.id,
        kind="calls",
        confidence=1.0,
    )
    guard = GuardNode(
        file_path="src/app.py",
        parent_symbol_id=sym.id,
        kind="auth_check",
        line=3,
    )
    assertion = AssertionNode(
        file_path="tests/test_app.py",
        parent_symbol_id="tests/test_app.py::module::test_login",
        kind="assert",
        line=8,
        raw_tag="assert resp.ok",
    )
    file_ir = FileIR(
        file_path="src/app.py",
        blob_sha="deadbeef",
        language="python",
        symbols=(sym,),
        edges=(edge,),
        guards=(guard,),
        assertions=(assertion,),
    )
    changed = ChangedFile(
        file_path="src/app.py",
        status="modified",
        old_path=None,
        old_blob_sha="111111",
        new_blob_sha="222222",
        old_content="pass",
        new_content="return True",
        added_lines=1,
        deleted_lines=1,
    )
    violation = Violation(
        rule_id=SG_ASSERT_DEL,
        severity="BLOCK",
        file_path="tests/test_app.py",
        line=8,
        symbol="test_login",
        message="Assertion removed.",
        suggested_action="Restore the deleted assertion.",
    )
    finding = AuditRouteFinding(
        file_path="src/routes.py",
        line=12,
        http_method="POST",
        route_path="/login",
        handler_symbol="login_route",
        missing_checks=("rate_limit",),
    )
    output = CheckOutput(
        status="BLOCK",
        exit_code=2,
        mode_hint="preventive",
        violations=[violation],
        route_findings=[finding],
        metrics={"impacted_nodes": 3, "elapsed_ms": 14.5},
    )
    return {
        "SymbolNode": (sym, "name", "other"),
        "ReferenceEdge": (edge, "confidence", 0.3),
        "GuardNode": (guard, "line", 99),
        "AssertionNode": (assertion, "raw_tag", "changed"),
        "FileIR": (file_ir, "blob_sha", "other"),
        "ChangedFile": (changed, "status", "deleted"),
        "Violation": (violation, "severity", "WARN"),
        "AuditRouteFinding": (finding, "http_method", "GET"),
        "CheckOutput": (output, "exit_code", 0),
    }


def test_all_ir_dataclasses_are_frozen() -> None:
    samples = _make_sample_objects()
    for name, (instance, attr, new_value) in samples.items():
        with pytest.raises(FrozenInstanceError, match=attr):
            setattr(instance, attr, new_value)  # type: ignore[misc]
        assert instance is not None, name


def test_check_output_uses_independent_default_factories() -> None:
    first = CheckOutput(status="PASS", exit_code=0, mode_hint="preventive")
    second = CheckOutput(status="PASS", exit_code=0, mode_hint="cleanup")
    assert first.violations == []
    assert first.route_findings == []
    assert first.metrics == {}
    assert first.violations is not second.violations
    assert first.route_findings is not second.route_findings
    assert first.metrics is not second.metrics


def test_check_output_serializes_to_json() -> None:
    output = _make_sample_objects()["CheckOutput"][0]
    payload = json.loads(json.dumps(asdict(output)))
    assert payload["status"] == "BLOCK"
    assert payload["exit_code"] == 2
    assert payload["violations"][0]["rule_id"] == SG_ASSERT_DEL
    assert payload["route_findings"][0]["missing_checks"] == ["rate_limit"]
    assert payload["metrics"]["impacted_nodes"] == 3


def test_canonical_rule_ids_are_unique_and_registered() -> None:
    assert len(EXPECTED_RULE_IDS) == 22
    assert len(set(EXPECTED_RULE_IDS)) == 22
    assert set(RULE_REGISTRY.keys()) == set(EXPECTED_RULE_IDS)
    for rule_id in EXPECTED_RULE_IDS:
        assert rule_id.startswith("SG-")
        spec = RULE_REGISTRY[rule_id]
        assert isinstance(spec, RuleSpec)
        assert spec.rule_id == rule_id
        with pytest.raises(FrozenInstanceError):
            spec.description = "mutated"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (r"src\scopeguard\ir\models.py", "src/scopeguard/ir/models.py"),
        ("./src/app.py", "src/app.py"),
        (r".\src\app.py", "src/app.py"),
        ("src//a/./b/../c.py", "src/a/c.py"),
        ("src\\pkg\\..\\util.py", "src/util.py"),
        ("README.md", "README.md"),
    ],
)
def test_normalize_repo_path_relative_and_windows(raw: str, expected: str) -> None:
    assert normalize_repo_path(raw) == expected


def test_normalize_repo_path_with_windows_absolute_root() -> None:
    root = r"C:\Users\dev\scopeguard"
    target = r"C:\Users\dev\scopeguard\src\scopeguard\ir\models.py"
    assert normalize_repo_path(target, repo_root=root) == "src/scopeguard/ir/models.py"


def test_normalize_repo_path_with_posix_absolute_root(tmp_path: Path) -> None:
    target = tmp_path / "src" / "app.py"
    assert normalize_repo_path(target, repo_root=tmp_path) == "src/app.py"


def test_normalize_repo_path_rejects_empty_and_escape() -> None:
    with pytest.raises(ValueError):
        normalize_repo_path("")
    with pytest.raises(ValueError):
        normalize_repo_path("   ")
    with pytest.raises(ValueError):
        normalize_repo_path("../outside.py")
    with pytest.raises(ValueError):
        normalize_repo_path(r"C:\other\repo\file.py", repo_root=r"C:\scopeguard")
    with pytest.raises(ValueError):
        normalize_repo_path(r"C:\scopeguard\file.py")


def test_protocol_interfaces_are_importable() -> None:
    for proto in (
        ParserProtocol,
        CacheStoreProtocol,
        GraphEngineProtocol,
        HistoryMinerProtocol,
        VerifierProtocol,
        ReporterProtocol,
    ):
        assert hasattr(proto, "__protocol_attrs__")
