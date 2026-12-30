"""Unit tests for Stage B verifier (structural bloat & dead helpers)."""

from __future__ import annotations

from scopeguard.ir.models import (
    AssertionNode,
    ChangedFile,
    EdgeKind,
    FileIR,
    Language,
    ReferenceEdge,
    SymbolKind,
    SymbolNode,
)
from scopeguard.ir.rules import SG_BLOAT_COMPLEXITY, SG_DEAD_HELPER
from scopeguard.verifiers.stage_b import (
    StageBThresholds,
    verify_stage_b,
    verify_stage_b_file,
)


class _StubGraphWithGetIncomingEdges:
    """Stub mimicking GraphStore.get_incoming_edges(symbol_id, kind=...)."""

    def __init__(self, edges: list[ReferenceEdge]) -> None:
        self._edges = edges

    def get_incoming_edges(
        self, symbol_id: str, kind: EdgeKind | None = None
    ) -> tuple[ReferenceEdge, ...]:
        return tuple(
            e
            for e in self._edges
            if e.target_id == symbol_id and (kind is None or e.kind == kind)
        )


class _StubGraphWithIncomingEdges:
    """Stub mimicking GraphStore.incoming_edges(symbol_id, kind=...)."""

    def __init__(self, edges: list[ReferenceEdge]) -> None:
        self._edges = edges

    def incoming_edges(
        self, symbol_id: str, kind: EdgeKind | None = None
    ) -> tuple[ReferenceEdge, ...]:
        return tuple(
            e
            for e in self._edges
            if e.target_id == symbol_id and (kind is None or e.kind == kind)
        )


class _StubGraphWithReverseBFS:
    """Stub mimicking GraphEngineProtocol.reverse_bfs(symbol_ids, max_hops=...)."""

    def __init__(self, callers_by_target: dict[str, set[str]]) -> None:
        self._callers = callers_by_target

    def reverse_bfs(self, symbol_ids: list[str], max_hops: int = 3) -> set[str]:
        result: set[str] = set()
        for sid in symbol_ids:
            result.update(self._callers.get(sid, set()))
        return result


def _sym(
    name: str,
    *,
    file_path: str = "src/service.py",
    kind: SymbolKind = "function",
    start_line: int = 10,
    end_line: int = 30,
    loc: int = 20,
    max_nesting: int = 2,
    is_public: bool = True,
) -> SymbolNode:
    return SymbolNode(
        id=f"{file_path}::{name}",
        name=name,
        kind=kind,
        file_path=file_path,
        start_line=start_line,
        end_line=end_line,
        loc=loc,
        max_nesting=max_nesting,
        is_public=is_public,
        signature_hash=f"sig_{name}",
    )


def _make_ir(
    *,
    file_path: str = "src/service.py",
    blob_sha: str = "abc123",
    language: Language = "python",
    symbols: tuple[SymbolNode, ...] = (),
    edges: tuple[ReferenceEdge, ...] = (),
    assertions: tuple[AssertionNode, ...] = (),
) -> FileIR:
    return FileIR(
        file_path=file_path,
        blob_sha=blob_sha,
        language=language,
        symbols=symbols,
        edges=edges,
        assertions=assertions,
    )


def _changed(
    file_path: str = "src/service.py",
    status: str = "modified",
    new_content: str | None = None,
) -> ChangedFile:
    return ChangedFile(
        file_path=file_path,
        status=status,  # type: ignore[arg-type]
        new_content=new_content,
    )


def test_bloat_complexity_modified_function_nesting_delta_triggers() -> None:
    before = _make_ir(symbols=(_sym("process_order", loc=15, max_nesting=1),))
    after = _make_ir(
        blob_sha="def456",
        symbols=(_sym("process_order", loc=55, max_nesting=3, end_line=65),),
    )

    violations = verify_stage_b_file(_changed(), before, after)
    assert len(violations) == 1
    v = violations[0]
    assert v.rule_id == SG_BLOAT_COMPLEXITY
    assert v.severity == "WARN"
    assert v.file_path == "src/service.py"
    assert v.line == 10
    assert v.symbol == "src/service.py::process_order"


def test_bloat_complexity_abs_nesting_five_triggers_even_with_delta_one() -> None:
    before = _make_ir(symbols=(_sym("deep_fn", loc=20, max_nesting=4),))
    after = _make_ir(
        blob_sha="def456",
        symbols=(_sym("deep_fn", loc=60, max_nesting=5, end_line=70),),
    )

    violations = verify_stage_b_file(_changed(), before, after)
    assert len(violations) == 1
    assert violations[0].rule_id == SG_BLOAT_COMPLEXITY
    assert violations[0].severity == "WARN"


def test_bloat_complexity_newly_added_function_triggers() -> None:
    after = _make_ir(
        blob_sha="def456",
        symbols=(_sym("new_handler", loc=42, max_nesting=3, is_public=True),),
    )

    violations = verify_stage_b_file(_changed(status="added"), None, after)
    assert len(violations) == 1
    assert violations[0].rule_id == SG_BLOAT_COMPLEXITY


def test_bloat_complexity_small_or_shallow_edits_not_flagged() -> None:
    before = _make_ir(
        symbols=(
            _sym("small_deep", loc=10, max_nesting=1),
            _sym("large_flat", loc=10, max_nesting=2),
        )
    )
    after = _make_ir(
        blob_sha="def456",
        symbols=(
            # Net added LOC = 39 (< 40), even though nesting jumped by +4
            _sym("small_deep", loc=49, max_nesting=5),
            # Net added LOC = 50 (>= 40), but nesting_delta = 1 and max_nesting = 3 (< 5)
            _sym("large_flat", loc=60, max_nesting=3),
        ),
    )

    assert verify_stage_b_file(_changed(), before, after) == []


def test_preexisting_bloat_without_new_loc_not_flagged() -> None:
    before = _make_ir(symbols=(_sym("legacy_fn", loc=120, max_nesting=7),))
    after = _make_ir(
        blob_sha="def456",
        symbols=(_sym("legacy_fn", loc=125, max_nesting=7),),
    )

    assert verify_stage_b_file(_changed(), before, after) == []


def test_bloat_complexity_ignores_non_function_symbols_and_respects_thresholds() -> None:
    before = _make_ir(
        symbols=(
            _sym("BigClass", kind="class", loc=10, max_nesting=1),
            _sym("custom_fn", loc=10, max_nesting=1),
        )
    )
    after = _make_ir(
        blob_sha="def456",
        symbols=(
            _sym("BigClass", kind="class", loc=80, max_nesting=6),
            _sym("custom_fn", loc=30, max_nesting=3),
        ),
    )

    assert verify_stage_b_file(_changed(), before, after) == []

    custom = StageBThresholds(bloat_min_loc=20, bloat_nesting_delta=2, bloat_abs_nesting=5)
    violations = verify_stage_b_file(_changed(), before, after, thresholds=custom)
    assert len(violations) == 1
    assert violations[0].symbol == "src/service.py::custom_fn"


def test_dead_helper_newly_added_private_unreferenced_flagged() -> None:
    before = _make_ir(symbols=(_sym("handle_req", is_public=True),))
    after = _make_ir(
        blob_sha="def456",
        symbols=(
            _sym("handle_req", is_public=True),
            _sym("_unused_helper", start_line=40, end_line=52, loc=12, is_public=False),
        ),
    )
    graph = _StubGraphWithIncomingEdges([])

    violations = verify_stage_b_file(_changed(), before, after, graph=graph)
    assert len(violations) == 1
    v = violations[0]
    assert v.rule_id == SG_DEAD_HELPER
    assert v.severity == "WARN"
    assert v.line == 40
    assert v.symbol == "src/service.py::_unused_helper"


def test_dead_helper_ignores_non_call_edges_and_self_recursion() -> None:
    helper_id = "src/service.py::_self_rec"
    after = _make_ir(
        blob_sha="def456",
        symbols=(_sym("_self_rec", loc=10, is_public=False),),
    )
    graph = _StubGraphWithIncomingEdges(
        [
            ReferenceEdge("src/service.py", helper_id, "contains", 1.0),
            ReferenceEdge("src/other.py", helper_id, "imports", 1.0),
            ReferenceEdge(helper_id, helper_id, "calls", 1.0),
        ]
    )

    violations = verify_stage_b_file(_changed(status="added"), None, after, graph=graph)
    assert len(violations) == 1
    assert violations[0].rule_id == SG_DEAD_HELPER


def test_dead_helper_called_private_helper_not_flagged() -> None:
    caller_id = "src/service.py::handle_req"
    helper_id = "src/service.py::_format_resp"
    before = _make_ir(symbols=(_sym("handle_req", is_public=True),))
    after = _make_ir(
        blob_sha="def456",
        symbols=(
            _sym("handle_req", is_public=True),
            _sym("_format_resp", loc=10, is_public=False),
        ),
        edges=(ReferenceEdge(caller_id, helper_id, "calls", 1.0),),
    )

    # 1. GraphStore-compatible stub
    graph_edges = _StubGraphWithIncomingEdges(
        [ReferenceEdge(caller_id, helper_id, "calls", 1.0)]
    )
    assert verify_stage_b_file(_changed(), before, after, graph=graph_edges) == []

    # 2. GraphEngineProtocol-compatible reverse_bfs stub
    graph_bfs = _StubGraphWithReverseBFS({helper_id: {caller_id}})
    assert verify_stage_b_file(_changed(), before, after, graph=graph_bfs) == []

    # 3. graph=None fallback to after_ir.edges
    assert verify_stage_b_file(_changed(), before, after, graph=None) == []


def test_dead_helper_cross_file_caller_via_get_incoming_edges_not_flagged() -> None:
    helper_id = "src/service.py::_format_resp"
    cross_file_caller = "src/routes.py::get_order"
    after = _make_ir(
        blob_sha="def456",
        symbols=(_sym("_format_resp", loc=10, is_public=False),),
        edges=(),
    )
    graph = _StubGraphWithGetIncomingEdges(
        [ReferenceEdge(cross_file_caller, helper_id, "calls", 1.0)]
    )

    assert verify_stage_b_file(_changed(status="added"), None, after, graph=graph) == []


def test_dead_helper_ignores_public_entry_points_and_preexisting_dead_helpers() -> None:
    before = _make_ir(
        symbols=(_sym("_legacy_dead", loc=12, is_public=False),),
    )
    after = _make_ir(
        blob_sha="def456",
        symbols=(
            _sym("_legacy_dead", loc=14, is_public=False),
            _sym("public_endpoint", loc=15, is_public=True),
        ),
    )
    graph = _StubGraphWithIncomingEdges([])

    assert verify_stage_b_file(_changed(), before, after, graph=graph) == []


def test_inline_waivers_suppress_stage_b_rules_when_reasoned() -> None:
    content = (
        "# line 1\n"
        '# scopeguard: ignore SG-BLOAT-COMPLEXITY reason="state machine"\n'
        "def big_fn():\n"
        "    pass\n"
        "\n"
        "// scopeguard: ignore SG-DEAD-HELPER reason=\"registered via reflection\"\n"
        "def _hook():\n"
        "    pass\n"
    )
    after = _make_ir(
        blob_sha="def456",
        symbols=(
            _sym("big_fn", start_line=3, end_line=4, loc=50, max_nesting=5, is_public=True),
            _sym("_hook", start_line=7, end_line=8, loc=8, is_public=False),
        ),
    )
    assert (
        verify_stage_b_file(_changed(new_content=content, status="added"), None, after)
        == []
    )

    # Empty reason must NOT waive the violation
    bad_waiver = '# scopeguard: ignore SG-DEAD-HELPER reason="   "\ndef _hook():\n    pass\n'
    after_bad = _make_ir(
        blob_sha="def456",
        symbols=(_sym("_hook", start_line=2, end_line=3, loc=8, is_public=False),),
    )
    violations = verify_stage_b_file(
        _changed(new_content=bad_waiver, status="added"), None, after_bad
    )
    assert len(violations) == 1
    assert violations[0].rule_id == SG_DEAD_HELPER


def test_verify_stage_b_batch_and_deleted_file() -> None:
    deleted = _changed(file_path="src/old.py", status="deleted")
    added = _changed(file_path="src/new.py", status="added")
    after_added = _make_ir(
        file_path="src/new.py",
        blob_sha="xyz",
        symbols=(_sym("_dead", file_path="src/new.py", loc=10, is_public=False),),
    )

    violations = verify_stage_b([(deleted, _make_ir(), None), (added, None, after_added)])
    assert len(violations) == 1
    assert violations[0].file_path == "src/new.py"
    assert violations[0].rule_id == SG_DEAD_HELPER
