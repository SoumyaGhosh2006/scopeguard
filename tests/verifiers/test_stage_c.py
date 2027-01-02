"""Unit tests for Stage C verifier (scope policy, BM25 drift, public signature changes)."""

from __future__ import annotations

from scopeguard.ir.models import ChangedFile, FileIR, Language, SymbolNode
from scopeguard.ir.rules import (
    SG_PUBLIC_SIG_CHANGE,
    SG_SCOPE_DRIFT,
    SG_SCOPE_POLICY,
)
from scopeguard.verifiers.pipeline import PipelineConfig, run_verification_pipeline
from scopeguard.verifiers.stage_c import verify_stage_c


def _sym(
    name: str,
    *,
    file_path: str = "src/auth/jwt.py",
    is_public: bool = True,
    signature_hash: str = "sig_v1",
    start_line: int = 10,
    end_line: int = 20,
) -> SymbolNode:
    return SymbolNode(
        id=f"{file_path}::{name}",
        name=name,
        kind="function",
        file_path=file_path,
        start_line=start_line,
        end_line=end_line,
        loc=end_line - start_line + 1,
        max_nesting=1,
        is_public=is_public,
        signature_hash=signature_hash,
    )


def _ir(
    file_path: str,
    *symbols: SymbolNode,
    language: Language = "python",
    blob_sha: str = "sha1",
) -> FileIR:
    return FileIR(
        file_path=file_path,
        blob_sha=blob_sha,
        language=language,
        symbols=symbols,
    )


def _cf(
    file_path: str,
    *,
    status: str = "modified",
    new_content: str | None = None,
) -> ChangedFile:
    return ChangedFile(
        file_path=file_path,
        status=status,  # type: ignore[arg-type]
        new_content=new_content,
    )


# --- SG-SCOPE-POLICY tests ---


def test_deny_paths_blocks_matching_file() -> None:
    cfg = PipelineConfig(deny_paths=("secrets/**", "infra/*.tf"))
    violations = verify_stage_c(
        [(_cf("secrets/prod.env"), None, None)],
        task="update prod env",
        config=cfg,
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_SCOPE_POLICY
    assert violations[0].severity == "BLOCK"
    assert violations[0].file_path == "secrets/prod.env"


def test_deny_paths_overrides_allow_paths() -> None:
    cfg = PipelineConfig(
        allow_paths=("src/**/*.py",),
        deny_paths=("src/auth/legacy.py",),
    )
    violations = verify_stage_c(
        [(_cf("src/auth/legacy.py"), None, None)],
        task="update legacy auth",
        config=cfg,
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_SCOPE_POLICY
    assert violations[0].severity == "BLOCK"


def test_allow_paths_enforcement_and_recursive_globs() -> None:
    cfg = PipelineConfig(allow_paths=("./src/**/*.py",))
    # Matches zero-directory and nested-directory under src/
    in_scope_direct = _cf(".\\src\\app.py")
    in_scope_nested = _cf("src/auth/jwt.py")
    out_of_scope = _cf("billing/invoice.py")

    violations = verify_stage_c(
        [
            (in_scope_direct, None, _ir("src/app.py", _sym("app", file_path="src/app.py"))),
            (in_scope_nested, None, _ir("src/auth/jwt.py", _sym("jwt", file_path="src/auth/jwt.py"))),
            (out_of_scope, None, _ir("billing/invoice.py", _sym("invoice", file_path="billing/invoice.py"))),
        ],
        task="",
        config=cfg,
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_SCOPE_POLICY
    assert violations[0].file_path == "billing/invoice.py"


def test_empty_allow_paths_permits_non_denied_files() -> None:
    cfg = PipelineConfig(allow_paths=(), deny_paths=("migrations/**",))
    violations = verify_stage_c(
        [(_cf("src/auth/jwt.py"), None, _ir("src/auth/jwt.py", _sym("verify_jwt")))],
        task="fix verify jwt",
        config=cfg,
    )
    assert violations == []


# --- SG-SCOPE-DRIFT tests ---


def test_blank_task_skips_scope_drift() -> None:
    violations = verify_stage_c(
        [(_cf("unrelated/billing.py"), None, _ir("unrelated/billing.py", _sym("charge")))],
        task="   ",
    )
    assert violations == []


def test_single_file_unrelated_task_triggers_drift() -> None:
    violations = verify_stage_c(
        [
            (
                _cf("src/billing/invoice.py"),
                None,
                _ir("src/billing/invoice.py", _sym("generate_invoice", file_path="src/billing/invoice.py")),
            )
        ],
        task="fix jwt token expiration",
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_SCOPE_DRIFT
    assert violations[0].severity == "WARN"
    assert violations[0].file_path == "src/billing/invoice.py"


def test_multi_file_bm25_drift_flags_low_ratio_file() -> None:
    jwt_ir = _ir(
        "src/auth/jwt.py",
        _sym("verify_jwt_token", file_path="src/auth/jwt.py"),
        _sym("refresh_jwt_token", file_path="src/auth/jwt.py"),
    )
    billing_ir = _ir(
        "src/billing/invoice.py",
        _sym("calculate_invoice_total", file_path="src/billing/invoice.py"),
    )
    violations = verify_stage_c(
        [
            (_cf("src/auth/jwt.py"), None, jwt_ir),
            (_cf("src/billing/invoice.py"), None, billing_ir),
        ],
        task="fix jwt token verification",
    )
    assert [v.file_path for v in violations] == ["src/billing/invoice.py"]
    assert violations[0].rule_id == SG_SCOPE_DRIFT
    assert violations[0].severity == "WARN"


def test_multi_file_bm25_ratio_threshold_with_explicit_scores() -> None:
    cfg = PipelineConfig(bm25_drift_ratio=0.15)
    violations = verify_stage_c(
        [
            (_cf("src/auth/jwt.py"), None, None),
            (_cf("src/auth/session.py"), None, None),
            (_cf("src/billing/ledger.py"), None, None),
        ],
        task="update jwt auth",
        config=cfg,
        bm25_scores={
            "src/auth/jwt.py": 10.0,
            "src/auth/session.py": 2.0,  # 2.0 >= 1.5 -> allowed
            "src/billing/ledger.py": 1.0,  # 1.0 < 1.5 -> drift
        },
    )
    assert [v.file_path for v in violations] == ["src/billing/ledger.py"]
    assert violations[0].rule_id == SG_SCOPE_DRIFT


def test_matching_test_file_exemptions_python_and_ts() -> None:
    pairs = [
        (
            _cf("src/auth/jwt.py"),
            None,
            _ir("src/auth/jwt.py", _sym("verify_jwt", file_path="src/auth/jwt.py")),
        ),
        (
            _cf("tests/auth/test_jwt.py"),
            None,
            _ir("tests/auth/test_jwt.py", _sym("test_valid_case", file_path="tests/auth/test_jwt.py")),
        ),
        (
            _cf("web/src/session.ts"),
            None,
            _ir("web/src/session.ts", _sym("createSession", file_path="web/src/session.ts"), language="typescript"),
        ),
        (
            _cf("web/tests/session.test.ts"),
            None,
            _ir("web/tests/session.test.ts", _sym("handlesExpiry", file_path="web/tests/session.test.ts"), language="typescript"),
        ),
    ]
    violations = verify_stage_c(
        pairs,
        task="fix jwt and session handling",
        bm25_scores={
            "src/auth/jwt.py": 5.0,
            "tests/auth/test_jwt.py": 0.0,
            "web/src/session.ts": 4.0,
            "web/tests/session.test.ts": 0.0,
        },
    )
    assert violations == []


def test_unmatched_test_file_is_not_exempt_from_drift() -> None:
    violations = verify_stage_c(
        [
            (_cf("src/auth/jwt.py"), None, None),
            (_cf("tests/test_billing.py"), None, None),
        ],
        task="fix jwt verification",
        bm25_scores={
            "src/auth/jwt.py": 5.0,
            "tests/test_billing.py": 0.0,
        },
    )
    assert [v.file_path for v in violations] == ["tests/test_billing.py"]
    assert violations[0].rule_id == SG_SCOPE_DRIFT


# --- SG-PUBLIC-SIG-CHANGE tests ---


def test_public_sig_change_inside_scope_does_not_trigger() -> None:
    before = _ir("src/auth/jwt.py", _sym("verify_jwt", signature_hash="old_sig"))
    after = _ir("src/auth/jwt.py", _sym("verify_jwt", signature_hash="new_sig"))
    violations = verify_stage_c(
        [(_cf("src/auth/jwt.py"), before, after)],
        task="update verify_jwt signature",
    )
    assert violations == []


def test_public_sig_change_outside_scope_triggers_warn() -> None:
    before = _ir(
        "src/billing/invoice.py",
        _sym("charge_card", file_path="src/billing/invoice.py", is_public=True, signature_hash="sig_1", start_line=15),
        _sym("_internal_calc", file_path="src/billing/invoice.py", is_public=False, signature_hash="priv_1", start_line=30),
        _sym("removed_pub", file_path="src/billing/invoice.py", is_public=True, signature_hash="rem_1", start_line=40),
    )
    after = _ir(
        "src/billing/invoice.py",
        _sym("charge_card", file_path="src/billing/invoice.py", is_public=True, signature_hash="sig_2", start_line=15),
        _sym("_internal_calc", file_path="src/billing/invoice.py", is_public=False, signature_hash="priv_2", start_line=30),
        _sym("added_pub", file_path="src/billing/invoice.py", is_public=True, signature_hash="add_1", start_line=50),
    )
    violations = verify_stage_c(
        [(_cf("src/billing/invoice.py"), before, after)],
        task="fix jwt token expiration",
    )
    rule_ids = [v.rule_id for v in violations]
    assert SG_SCOPE_DRIFT in rule_ids
    assert SG_PUBLIC_SIG_CHANGE in rule_ids
    sig_violations = [v for v in violations if v.rule_id == SG_PUBLIC_SIG_CHANGE]
    assert len(sig_violations) == 1
    assert sig_violations[0].severity == "WARN"
    assert sig_violations[0].symbol == "src/billing/invoice.py::charge_card"
    assert sig_violations[0].line == 15


# --- Reasoned Inline Waivers & Empty-Reason Rejection ---


def test_reasoned_inline_waivers_suppress_all_three_rules() -> None:
    cfg = PipelineConfig(deny_paths=("src/legacy/**",))
    before = _ir(
        "src/legacy/api.ts",
        _sym("handleRequest", file_path="src/legacy/api.ts", is_public=True, signature_hash="s1", start_line=5, end_line=12),
        language="typescript",
    )
    after = _ir(
        "src/legacy/api.ts",
        _sym("handleRequest", file_path="src/legacy/api.ts", is_public=True, signature_hash="s2", start_line=5, end_line=12),
        language="typescript",
    )
    content = (
        '// scopeguard: ignore SG-SCOPE-POLICY reason="Approved legacy adapter migration"\n'
        '// scopeguard: ignore SG-SCOPE-DRIFT reason="Touches legacy adapter for compatibility"\n'
        '// scopeguard: ignore SG-PUBLIC-SIG-CHANGE reason="Intentional parameter addition"\n'
        "export function handleRequest() {}\n"
    )
    violations = verify_stage_c(
        [(_cf("src/legacy/api.ts", new_content=content), before, after)],
        task="fix jwt verification",
        config=cfg,
    )
    assert violations == []


def test_empty_reason_inline_waiver_is_rejected() -> None:
    cfg = PipelineConfig(deny_paths=("src/legacy/**",))
    before = _ir(
        "src/legacy/api.py",
        _sym("handle_request", file_path="src/legacy/api.py", is_public=True, signature_hash="s1", start_line=4, end_line=8),
    )
    after = _ir(
        "src/legacy/api.py",
        _sym("handle_request", file_path="src/legacy/api.py", is_public=True, signature_hash="s2", start_line=4, end_line=8),
    )
    content = (
        '# scopeguard: ignore SG-SCOPE-POLICY reason=""\n'
        '# scopeguard: ignore SG-SCOPE-DRIFT reason="   "\n'
        '# scopeguard: ignore SG-PUBLIC-SIG-CHANGE reason=""\n'
        "def handle_request():\n"
        "    pass\n"
    )
    violations = verify_stage_c(
        [(_cf("src/legacy/api.py", new_content=content), before, after)],
        task="fix jwt verification",
        config=cfg,
    )
    rule_ids = {v.rule_id for v in violations}
    assert rule_ids == {SG_SCOPE_POLICY, SG_SCOPE_DRIFT, SG_PUBLIC_SIG_CHANGE}


def test_stage_c_hook_integrates_with_pipeline() -> None:
    cfg = PipelineConfig(deny_paths=("secrets/**",))
    output = run_verification_pipeline(
        [(_cf("secrets/keys.txt"), None, None)],
        task="update readme",
        config=cfg,
        stage_c_hook=verify_stage_c,
    )
    assert output.status == "BLOCK"
    assert output.exit_code == 2
    assert any(v.rule_id == SG_SCOPE_POLICY for v in output.violations)
