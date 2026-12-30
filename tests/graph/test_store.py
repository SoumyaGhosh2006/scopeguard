"""Unit tests for incremental GraphStore."""

from __future__ import annotations

from scopeguard.graph.store import EDGE_KINDS, NODE_KINDS, GraphStore
from scopeguard.ir.models import FileIR, ReferenceEdge, SymbolKind, SymbolNode


def _sym(
    sym_id: str,
    name: str,
    kind: SymbolKind,
    file_path: str,
    is_public: bool = True,
) -> SymbolNode:
    return SymbolNode(
        id=sym_id,
        name=name,
        kind=kind,
        file_path=file_path,
        start_line=1,
        end_line=10,
        loc=10,
        max_nesting=1,
        is_public=is_public,
        signature_hash=f"sig_{name}",
    )


def test_models_all_six_node_kinds_and_four_edge_kinds() -> None:
    store = GraphStore()
    assert len(NODE_KINDS) == 6
    assert len(EDGE_KINDS) == 4

    ir = FileIR(
        file_path="src/app.py",
        blob_sha="blob_1",
        language="python",
        symbols=(
            _sym("repo::root", "scopeguard", "repository", "src/app.py"),
            _sym("pkg::src", "src", "package", "src/app.py"),
            _sym("src/app.py", "app.py", "file", "src/app.py"),
            _sym("README.md", "README.md", "text_file", "src/app.py"),
            _sym("src/app.py::Base", "Base", "class", "src/app.py"),
            _sym("src/app.py::run", "run", "function", "src/app.py"),
        ),
        edges=(
            ReferenceEdge("pkg::src", "src/app.py", "contains", 1.0),
            ReferenceEdge("src/app.py::run", "src/util.py::helper", "calls", 1.0),
            ReferenceEdge("src/app.py", "src/util.py", "imports", 1.0),
            ReferenceEdge("src/app.py::Child", "src/app.py::Base", "extends", 1.0),
        ),
    )
    store.add_file_ir(ir)

    assert len(store.all_symbol_ids()) == 6
    assert len(store.get_file_symbols("src/app.py")) == 6
    assert len(store.get_outgoing_edges("src/app.py::run", kind="calls")) == 1
    assert len(store.get_incoming_edges("src/util.py::helper", kind="calls")) == 1
    assert len(store.get_outgoing_edges("pkg::src", kind="contains")) == 1
    assert len(store.get_outgoing_edges("src/app.py", kind="imports")) == 1
    assert len(store.get_incoming_edges("src/app.py::Base", kind="extends")) == 1


def test_incremental_delta_patch_preserves_untouched_files() -> None:
    store = GraphStore()
    ir_a = FileIR(
        file_path="src/a.py",
        blob_sha="sha_a1",
        language="python",
        symbols=(
            _sym("src/a.py", "a.py", "file", "src/a.py"),
            _sym("src/a.py::fn_a", "fn_a", "function", "src/a.py"),
            _sym("src/a.py::old_fn", "old_fn", "function", "src/a.py"),
        ),
        edges=(
            ReferenceEdge("src/a.py::fn_a", "src/b.py::fn_b", "calls", 1.0),
            ReferenceEdge("src/a.py::old_fn", "src/b.py::fn_b", "calls", 1.0),
        ),
    )
    ir_b = FileIR(
        file_path="src/b.py",
        blob_sha="sha_b1",
        language="python",
        symbols=(
            _sym("src/b.py", "b.py", "file", "src/b.py"),
            _sym("src/b.py::fn_b", "fn_b", "function", "src/b.py"),
        ),
        edges=(
            ReferenceEdge("src/b.py::fn_b", "src/a.py::fn_a", "calls", 1.0),
        ),
    )
    store.add_file_ir(ir_a)
    store.add_file_ir(ir_b)

    # Patch only src/a.py: remove old_fn, add new_fn, drop old_fn->fn_b edge.
    ir_a_v2 = FileIR(
        file_path="src/a.py",
        blob_sha="sha_a2",
        language="python",
        symbols=(
            _sym("src/a.py", "a.py", "file", "src/a.py"),
            _sym("src/a.py::fn_a", "fn_a", "function", "src/a.py"),
            _sym("src/a.py::new_fn", "new_fn", "function", "src/a.py"),
        ),
        edges=(
            ReferenceEdge("src/a.py::fn_a", "src/b.py::fn_b", "calls", 1.0),
        ),
    )
    store.patch_file_ir(ir_a_v2)

    assert store.get_symbol("src/a.py::old_fn") is None
    assert store.get_symbol("src/a.py::new_fn") is not None
    assert store.get_symbol("src/b.py::fn_b") is not None

    # Reverse adjacency on untouched fn_b reflects only the surviving edge from fn_a.
    incoming_b = store.get_incoming_edges("src/b.py::fn_b")
    assert incoming_b == (ReferenceEdge("src/a.py::fn_a", "src/b.py::fn_b", "calls", 1.0),)
    assert store.get_outgoing_edges("src/a.py::old_fn") == ()

    # Untouched file b's own outgoing edge remains intact.
    assert store.get_outgoing_edges("src/b.py::fn_b") == (
        ReferenceEdge("src/b.py::fn_b", "src/a.py::fn_a", "calls", 1.0),
    )


def test_remove_file_and_posix_path_normalization() -> None:
    store = GraphStore()
    ir = FileIR(
        file_path="./src\\mod.py",
        blob_sha="sha_m1",
        language="python",
        symbols=(_sym("src/mod.py::f", "f", "function", "src/mod.py"),),
        edges=(ReferenceEdge("src/mod.py::f", "src/other.py::g", "calls", 0.3),),
    )
    store.add_file_ir(ir)
    assert store.get_symbol("src/mod.py::f") is not None
    assert len(store.get_incoming_edges("src/other.py::g")) == 1

    store.remove_file("src/mod.py")
    assert store.get_symbol("src/mod.py::f") is None
    assert store.get_file_symbols("src/mod.py") == ()
    assert store.get_outgoing_edges("src/mod.py::f") == ()
    assert store.get_incoming_edges("src/other.py::g") == ()
