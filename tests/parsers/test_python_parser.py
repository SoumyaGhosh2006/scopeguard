"""Unit tests for the Python Tree-sitter parser frontend."""

from __future__ import annotations

from scopeguard.parsers.common import compute_signature_hash, format_symbol_id
from scopeguard.parsers.python_parser import parse_python_file


def test_extracts_classes_methods_nested_functions_and_edges() -> None:
    source = """
class BaseAuth:
    def _helper(self) -> bool:
        return True

class JwtAuth(BaseAuth):
    def verify(self, token: str) -> bool:
        def _inner(val: str) -> bool:
            return bool(val)
        return _inner(token)
"""
    file_ir = parse_python_file(r"src\auth\jwt.py", source, "sha_1")
    assert file_ir.file_path == "src/auth/jwt.py"
    assert file_ir.language == "python"

    sym_by_id = {s.id: s for s in file_ir.symbols}
    assert format_symbol_id("src/auth/jwt.py", "module", "BaseAuth") in sym_by_id
    assert format_symbol_id("src/auth/jwt.py", "BaseAuth", "_helper") in sym_by_id
    assert format_symbol_id("src/auth/jwt.py", "module", "JwtAuth") in sym_by_id
    verify_id = format_symbol_id("src/auth/jwt.py", "JwtAuth", "verify")
    inner_id = format_symbol_id("src/auth/jwt.py", "JwtAuth.verify", "_inner")
    assert verify_id in sym_by_id
    assert inner_id in sym_by_id
    assert sym_by_id[verify_id].is_public is True
    assert sym_by_id[inner_id].is_public is False

    extends_edges = [e for e in file_ir.edges if e.kind == "extends"]
    assert len(extends_edges) == 1
    assert extends_edges[0].source_id == format_symbol_id("src/auth/jwt.py", "module", "JwtAuth")
    assert extends_edges[0].target_id == format_symbol_id("src/auth/jwt.py", "module", "BaseAuth")

    contains_pairs = {(e.source_id, e.target_id) for e in file_ir.edges if e.kind == "contains"}
    assert (verify_id, inner_id) in contains_pairs


def test_nesting_depth_and_signature_hash_stability() -> None:
    src_a = """
def flat(x: int) -> int:
    return x + 1

def branchy(items: list[int]) -> int:
    if items:
        return 1
    elif items is not None:
        return 2
    for item in items:
        if item > 0:
            return item
    return 0
"""
    src_b = """
def flat(x:   int) -> int:
    # Body changed, formatting changed, signature semantically identical.
    y = x * 2
    return y
"""
    src_c = """
def flat(x: int, extra: bool = False) -> int:
    return x + 1
"""
    ir_a = parse_python_file("src/calc.py", src_a, "sha_a")
    ir_b = parse_python_file("src/calc.py", src_b, "sha_b")
    ir_c = parse_python_file("src/calc.py", src_c, "sha_c")

    syms_a = {s.name: s for s in ir_a.symbols}
    syms_b = {s.name: s for s in ir_b.symbols}
    syms_c = {s.name: s for s in ir_c.symbols}

    assert syms_a["flat"].max_nesting == 0
    assert syms_a["branchy"].max_nesting == 2
    assert syms_a["flat"].signature_hash == syms_b["flat"].signature_hash
    assert syms_a["flat"].signature_hash != syms_c["flat"].signature_hash
    assert compute_signature_hash("(x: int)", "int") == compute_signature_hash("(x:  int)", " int ")


def test_extracts_all_five_guard_kinds() -> None:
    source = """
def process(user, payload, raw):
    if not user.is_authenticated:
        raise PermissionError("denied")
    if isinstance(raw, str):
        pass
    if payload is None:
        return None
    if len(raw) == 0:
        raise ValueError("empty")
    try:
        return payload
    except ValueError:
        return None
"""
    file_ir = parse_python_file("src/service.py", source, "sha_g")
    guard_kinds = {g.kind for g in file_ir.guards}
    assert guard_kinds == {
        "auth_check",
        "type_guard",
        "null_check",
        "validation",
        "try_except",
    }
    fn_id = format_symbol_id("src/service.py", "module", "process")
    assert all(g.parent_symbol_id == fn_id for g in file_ir.guards)


def test_extracts_assertions_skips_suppressions_and_ignores_scopeguard_waivers() -> None:
    source = """
import pytest

@pytest.mark.skip(reason="flaky")
def test_sample():
    x = "café — 🚀"  # type: ignore[assignment]
    # noqa: F841
    # scopeguard: ignore SG-ASSERT-DEL reason="intentional refactor"
    assert x.startswith("café")
    with pytest.raises(ValueError):
        int(x)
"""
    before_ir = parse_python_file("tests/test_sample.py", source, "sha_before")
    after_source = source.replace('    assert x.startswith("café")\n', "")
    after_ir = parse_python_file("tests/test_sample.py", after_source, "sha_after")

    kinds = [a.kind for a in before_ir.assertions]
    assert "skip_marker" in kinds
    assert "assert" in kinds
    assert "pytest_raises" in kinds
    assert kinds.count("ignore_comment") == 2

    # Ensure skip_marker is attributed to the decorated function, not the file symbol.
    skip_markers = [a for a in before_ir.assertions if a.kind == "skip_marker"]
    assert len(skip_markers) == 1
    assert skip_markers[0].parent_symbol_id == format_symbol_id(
        "tests/test_sample.py", "module", "test_sample"
    )

    # Ensure ScopeGuard waiver is excluded from ignore_comment suppressions.
    assert not any("scopeguard: ignore" in a.raw_tag for a in before_ir.assertions)
    # Multi-byte UTF-8 text is sliced accurately without mojibake.
    assert any('assert x.startswith("café")' in a.raw_tag for a in before_ir.assertions)

    before_asserts = sum(1 for a in before_ir.assertions if a.kind == "assert")
    after_asserts = sum(1 for a in after_ir.assertions if a.kind == "assert")
    assert before_asserts == 1
    assert after_asserts == 0


def test_syntax_error_resilience() -> None:
    broken = """
def good_before(x: int) -> int:
    return x

def broken_fn(a:
    return a

def good_after() -> None:
    assert True
"""
    file_ir = parse_python_file("src/broken.py", broken, "sha_broken")
    names = {s.name for s in file_ir.symbols}
    assert "good_before" in names
    assert "good_after" in names
    assert any(a.kind == "assert" for a in file_ir.assertions)
