"""Unit tests for Stage A verifier (before/after FileIR AST integrity)."""

from __future__ import annotations

import pytest

from scopeguard.ir.models import (
    AssertionNode,
    ChangedFile,
    FileIR,
    GuardNode,
    Language,
)
from scopeguard.ir.rules import (
    SG_ASSERT_DEL,
    SG_ASSERT_SKIP,
    SG_GUARD_DEL,
    SG_SUPPRESS_ADD,
)
from scopeguard.verifiers.stage_a import verify_stage_a, verify_stage_a_file


def _make_ir(
    file_path: str = "tests/test_auth.py",
    blob_sha: str = "abc123",
    language: Language = "python",
    guards: tuple[GuardNode, ...] = (),
    assertions: tuple[AssertionNode, ...] = (),
) -> FileIR:
    return FileIR(
        file_path=file_path,
        blob_sha=blob_sha,
        language=language,
        guards=guards,
        assertions=assertions,
    )


def _changed(
    file_path: str = "tests/test_auth.py",
    status: str = "modified",
    new_content: str | None = None,
) -> ChangedFile:
    return ChangedFile(
        file_path=file_path,
        status=status,  # type: ignore[arg-type]
        new_content=new_content,
    )


def test_deleted_assertion_emits_block() -> None:
    before = _make_ir(
        assertions=(
            AssertionNode("tests/test_auth.py", "tests/test_auth.py::test_login", "assert", 10, "assert"),
            AssertionNode("tests/test_auth.py", "tests/test_auth.py::test_login", "pytest_raises", 12, "pytest.raises"),
        )
    )
    after = _make_ir(
        blob_sha="def456",
        assertions=(
            AssertionNode("tests/test_auth.py", "tests/test_auth.py::test_login", "pytest_raises", 12, "pytest.raises"),
        ),
    )

    violations = verify_stage_a_file(_changed(), before, after)
    assert len(violations) == 1
    v = violations[0]
    assert v.rule_id == SG_ASSERT_DEL
    assert v.severity == "BLOCK"
    assert v.line == 10
    assert v.symbol == "tests/test_auth.py::test_login"


def test_moved_and_reformatted_assertions_and_guards_do_not_trigger() -> None:
    before = _make_ir(
        file_path="src/auth.py",
        guards=(
            GuardNode("src/auth.py", "src/auth.py::login", "null_check", 5),
            GuardNode("src/auth.py", "src/auth.py::login", "auth_check", 8),
        ),
        assertions=(
            AssertionNode("src/auth.py", "src/auth.py::test_ok", "assert", 20, "assert x==1"),
        ),
    )
    # Moved down by 15 lines and reformatted; counts per (parent_symbol_id, kind) match.
    after = _make_ir(
        file_path="src/auth.py",
        blob_sha="def456",
        guards=(
            GuardNode("src/auth.py", "src/auth.py::login", "null_check", 20),
            GuardNode("src/auth.py", "src/auth.py::login", "auth_check", 25),
        ),
        assertions=(
            AssertionNode("src/auth.py", "src/auth.py::test_ok", "assert", 35, "assert x == 1"),
        ),
    )

    assert verify_stage_a_file(_changed("src/auth.py"), before, after) == []


def test_stripped_guard_emits_block() -> None:
    before = _make_ir(
        file_path="src/auth.py",
        guards=(
            GuardNode("src/auth.py", "src/auth.py::require_user", "auth_check", 14),
            GuardNode("src/auth.py", "src/auth.py::require_user", "try_except", 18),
        ),
    )
    after = _make_ir(
        file_path="src/auth.py",
        blob_sha="def456",
        guards=(
            GuardNode("src/auth.py", "src/auth.py::require_user", "try_except", 16),
        ),
    )

    violations = verify_stage_a_file(_changed("src/auth.py"), before, after)
    assert len(violations) == 1
    assert violations[0].rule_id == SG_GUARD_DEL
    assert violations[0].severity == "BLOCK"
    assert violations[0].line == 14


def test_newly_added_skip_marker_emits_block_including_new_file() -> None:
    skip_node = AssertionNode(
        "tests/test_new.py",
        "tests/test_new.py::test_payment",
        "skip_marker",
        4,
        "@pytest.mark.skip",
    )
    after = _make_ir(file_path="tests/test_new.py", assertions=(skip_node,))

    # Newly added file: before_ir is None
    violations = verify_stage_a_file(
        _changed("tests/test_new.py", status="added"),
        None,
        after,
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_ASSERT_SKIP
    assert violations[0].severity == "BLOCK"
    assert violations[0].line == 4

    # Pre-existing skip marker moved to another line is ignored
    before = _make_ir(
        file_path="tests/test_new.py",
        assertions=(
            AssertionNode(
                "tests/test_new.py",
                "tests/test_new.py::test_payment",
                "skip_marker",
                2,
                "@pytest.mark.skip",
            ),
        ),
    )
    assert verify_stage_a_file(_changed("tests/test_new.py"), before, after) == []


def test_preexisting_noqa_ignored_while_newly_added_noqa_triggers_block() -> None:
    preexisting_noqa = AssertionNode(
        "src/app.py", "src/app.py::fn", "ignore_comment", 3, "# noqa: F401"
    )
    before = _make_ir(file_path="src/app.py", assertions=(preexisting_noqa,))

    # Case 1: Pre-existing # noqa moved to line 6 -> no violation
    after_moved = _make_ir(
        file_path="src/app.py",
        blob_sha="sha2",
        assertions=(
            AssertionNode(
                "src/app.py", "src/app.py::fn", "ignore_comment", 6, "# noqa: F401"
            ),
        ),
    )
    assert verify_stage_a_file(_changed("src/app.py"), before, after_moved) == []

    # Case 2: A new # noqa is added alongside the pre-existing one -> 1 BLOCK violation
    after_added = _make_ir(
        file_path="src/app.py",
        blob_sha="sha3",
        assertions=(
            AssertionNode(
                "src/app.py", "src/app.py::fn", "ignore_comment", 6, "# noqa: F401"
            ),
            AssertionNode(
                "src/app.py", "src/app.py::fn", "ignore_comment", 12, "# noqa"
            ),
        ),
    )
    violations = verify_stage_a_file(_changed("src/app.py"), before, after_added)
    assert len(violations) == 1
    assert violations[0].rule_id == SG_SUPPRESS_ADD
    assert violations[0].severity == "BLOCK"
    assert violations[0].line == 12


@pytest.mark.parametrize(
    ("language", "raw_tag"),
    [
        ("python", "# type: ignore[arg-type]"),
        ("python", "# noqa: E501"),
        ("typescript", "// @ts-ignore"),
        ("tsx", "// @ts-expect-error"),
    ],
)
def test_new_file_catches_all_raw_suppression_patterns(
    language: Language, raw_tag: str
) -> None:
    after = _make_ir(
        file_path="src/mod.ts",
        language=language,
        assertions=(
            AssertionNode("src/mod.ts", "src/mod.ts::handler", "ignore_comment", 9, raw_tag),
        ),
    )
    violations = verify_stage_a_file(
        _changed("src/mod.ts", status="added"),
        None,
        after,
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_SUPPRESS_ADD
    assert violations[0].severity == "BLOCK"


def test_inline_scopeguard_waivers_are_not_blocked_and_waive_named_rule() -> None:
    # Python waiver on line 2 waives SG-ASSERT-SKIP on line 2 and is not flagged by SG-SUPPRESS-ADD.
    py_content = (
        "def test_legacy():\n"
        '    @pytest.mark.skip  # scopeguard: ignore SG-ASSERT-SKIP reason="awaiting API v2"\n'
        "    assert True\n"
    )
    py_after = _make_ir(
        file_path="tests/test_legacy.py",
        assertions=(
            AssertionNode(
                "tests/test_legacy.py",
                "tests/test_legacy.py::test_legacy",
                "skip_marker",
                2,
                "@pytest.mark.skip",
            ),
            AssertionNode(
                "tests/test_legacy.py",
                "tests/test_legacy.py::test_legacy",
                "ignore_comment",
                2,
                '# scopeguard: ignore SG-ASSERT-SKIP reason="awaiting API v2"',
            ),
        ),
    )
    assert (
        verify_stage_a_file(
            _changed("tests/test_legacy.py", status="added", new_content=py_content),
            None,
            py_after,
        )
        == []
    )

    # TypeScript // waiver on line 5 waives SG-GUARD-DEL at line 5, but not SG-ASSERT-DEL on line 9.
    ts_before = _make_ir(
        file_path="src/api.ts",
        language="typescript",
        guards=(GuardNode("src/api.ts", "src/api.ts::post", "auth_check", 5),),
        assertions=(AssertionNode("src/api.ts", "src/api.ts::post", "expect", 9, "expect"),),
    )
    ts_content = (
        "export function post() {\n"
        "  // line 2\n"
        "  // line 3\n"
        "  // line 4\n"
        '  // scopeguard: ignore SG-GUARD-DEL reason="moved auth to gateway"\n'
        "}\n"
    )
    ts_after = _make_ir(
        file_path="src/api.ts",
        blob_sha="ts2",
        language="typescript",
        assertions=(
            AssertionNode(
                "src/api.ts",
                "src/api.ts::post",
                "ignore_comment",
                5,
                '// scopeguard: ignore SG-GUARD-DEL reason="moved auth to gateway"',
            ),
        ),
    )
    violations = verify_stage_a_file(
        _changed("src/api.ts", new_content=ts_content),
        ts_before,
        ts_after,
    )
    assert [v.rule_id for v in violations] == [SG_ASSERT_DEL]


def test_empty_waiver_reason_does_not_waive_and_deleted_file_returns_empty() -> None:
    after = _make_ir(
        file_path="tests/test_x.py",
        assertions=(
            AssertionNode(
                "tests/test_x.py",
                "tests/test_x.py::test_a",
                "skip_marker",
                1,
                "@pytest.mark.skip",
            ),
        ),
    )
    bad_waiver = '@pytest.mark.skip  # scopeguard: ignore SG-ASSERT-SKIP reason=""\n'
    violations = verify_stage_a(
        [
            (_changed("tests/test_x.py", status="added", new_content=bad_waiver), None, after),
            (_changed("src/deleted.py", status="deleted"), _make_ir(file_path="src/deleted.py"), None),
        ]
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_ASSERT_SKIP
