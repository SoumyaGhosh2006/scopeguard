"""Architecture and dependency guardrail tests enforced by CI."""

from __future__ import annotations

import ast
import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SRC_ROOT = REPO_ROOT / "src" / "scopeguard"
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"

TREE_SITTER_MODULES = frozenset(
    {
        "tree_sitter",
        "tree_sitter_python",
        "tree_sitter_typescript",
    }
)

BANNED_DEPENDENCIES = frozenset(
    {
        "fastapi",
        "flask",
        "django",
        "react",
        "next",
        "openai",
        "anthropic",
        "google-genai",
        "langchain",
        "litellm",
        "requests",
        "httpx",
        "typer",
        "click",
        "rich",
        "pyyaml",
    }
)

_GIT_CLEAN_PATTERN = re.compile(r"\bgit\s+clean\b", re.IGNORECASE)
_DEP_NAME_SPLIT = re.compile(r"[\s\[<>=!~;@]")


def _iter_python_files(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*.py") if p.is_file())


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _collect_docstring_nodes(tree: ast.AST) -> set[int]:
    """Return object IDs of module/class/function docstring Constant nodes."""
    docstring_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)
        ):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                docstring_ids.add(id(node.body[0].value))
    return docstring_ids


def _normalize_dep_name(spec: str) -> str:
    return _DEP_NAME_SPLIT.split(spec.strip(), maxsplit=1)[0].lower().replace("_", "-")


def find_tree_sitter_violations(src_root: Path) -> list[str]:
    parsers_dir = src_root / "parsers"
    violations: list[str] = []
    for py_file in _iter_python_files(src_root):
        if _is_inside(py_file, parsers_dir):
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", maxsplit=1)[0]
                    if top in TREE_SITTER_MODULES:
                        violations.append(
                            f"{py_file.relative_to(src_root).as_posix()}:{node.lineno}: "
                            f"forbidden import '{alias.name}'"
                        )
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".", maxsplit=1)[0]
                if top in TREE_SITTER_MODULES:
                    violations.append(
                        f"{py_file.relative_to(src_root).as_posix()}:{node.lineno}: "
                        f"forbidden import from '{node.module}'"
                    )
    return violations


def find_shell_true_violations(src_root: Path) -> list[str]:
    violations: list[str] = []
    for py_file in _iter_python_files(src_root):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if (
                        kw.arg == "shell"
                        and isinstance(kw.value, ast.Constant)
                        and kw.value.value is True
                    ):
                        violations.append(
                            f"{py_file.relative_to(src_root).as_posix()}:{node.lineno}: "
                            "forbidden shell=True"
                        )
    return violations


def find_git_clean_violations(src_root: Path) -> list[str]:
    """Flag 'git clean' in non-docstring AST string constants and arg lists/tuples."""
    violations: list[str] = []
    for py_file in _iter_python_files(src_root):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        docstring_ids = _collect_docstring_nodes(tree)
        rel = py_file.relative_to(src_root).as_posix()

        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and id(node) not in docstring_ids
                and _GIT_CLEAN_PATTERN.search(node.value)
            ):
                violations.append(f"{rel}:{node.lineno}: forbidden 'git clean' string")
            elif isinstance(node, (ast.List, ast.Tuple)):
                elts = node.elts
                for left, right in zip(elts, elts[1:]):
                    if (
                        isinstance(left, ast.Constant)
                        and isinstance(left.value, str)
                        and isinstance(right, ast.Constant)
                        and isinstance(right.value, str)
                        and left.value.strip().lower() == "git"
                        and right.value.strip().lower() == "clean"
                    ):
                        violations.append(
                            f"{rel}:{node.lineno}: forbidden ['git', 'clean'] command"
                        )
                        break
    return violations


def find_banned_dependency_violations(pyproject_path: Path) -> list[str]:
    data = tomllib.loads(pyproject_path.read_text(encoding="utf-8"))
    violations: list[str] = []

    project_deps = data.get("project", {}).get("dependencies", [])
    for entry in project_deps:
        if isinstance(entry, str):
            name = _normalize_dep_name(entry)
            if name in BANNED_DEPENDENCIES:
                violations.append(f"[project].dependencies: banned dependency '{name}'")

    dep_groups = data.get("dependency-groups", {})
    for group_name, entries in dep_groups.items():
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if isinstance(entry, str):
                name = _normalize_dep_name(entry)
                if name in BANNED_DEPENDENCIES:
                    violations.append(
                        f"[dependency-groups].{group_name}: banned dependency '{name}'"
                    )

    return violations


# --- Repository guardrail checks ---


def test_no_tree_sitter_outside_parsers() -> None:
    violations = find_tree_sitter_violations(SRC_ROOT)
    assert not violations, "tree_sitter imported outside parsers/:\n" + "\n".join(
        violations
    )


def test_no_shell_true_in_src() -> None:
    violations = find_shell_true_violations(SRC_ROOT)
    assert not violations, "shell=True found in src/:\n" + "\n".join(violations)


def test_no_git_clean_in_src() -> None:
    violations = find_git_clean_violations(SRC_ROOT)
    assert not violations, "git clean found in src/:\n" + "\n".join(violations)


def test_no_banned_dependencies() -> None:
    violations = find_banned_dependency_violations(PYPROJECT_PATH)
    assert not violations, "Banned dependencies found in pyproject.toml:\n" + "\n".join(
        violations
    )


# --- Self-tests verifying the guardrails catch planted violations ---


def test_guardrail_catches_tree_sitter_outside_parsers(tmp_path: Path) -> None:
    (tmp_path / "parsers").mkdir()
    (tmp_path / "parsers" / "py_parser.py").write_text(
        "import tree_sitter\nfrom tree_sitter_python import language\n",
        encoding="utf-8",
    )
    (tmp_path / "bad.py").write_text("import tree_sitter\n", encoding="utf-8")
    (tmp_path / "bad_from.py").write_text(
        "from tree_sitter_typescript import language_typescript\n",
        encoding="utf-8",
    )
    violations = find_tree_sitter_violations(tmp_path)
    assert len(violations) == 2
    assert any("bad.py" in v for v in violations)
    assert any("bad_from.py" in v for v in violations)


def test_guardrail_catches_shell_true_only_in_calls(tmp_path: Path) -> None:
    (tmp_path / "ok.py").write_text(
        '# Never pass shell=True\n"""Do not use shell=True."""\n',
        encoding="utf-8",
    )
    (tmp_path / "bad.py").write_text(
        "import subprocess\nsubprocess.run(['echo', 'hi'], shell=True)\n",
        encoding="utf-8",
    )
    violations = find_shell_true_violations(tmp_path)
    assert len(violations) == 1
    assert "bad.py" in violations[0]


def test_guardrail_catches_git_clean_but_ignores_comments_and_docstrings(
    tmp_path: Path,
) -> None:
    (tmp_path / "ok.py").write_text(
        '"""Never run git clean -fd in rollback."""\n'
        "# git clean is banned by CI\n"
        "def helper():\n"
        '    """Avoid git clean here too."""\n'
        "    return ['git', 'status']\n",
        encoding="utf-8",
    )
    (tmp_path / "bad_str.py").write_text(
        'CMD = "git clean -fd"\n',
        encoding="utf-8",
    )
    (tmp_path / "bad_list.py").write_text(
        'ARGS = ["git", "clean", "-fd"]\n',
        encoding="utf-8",
    )
    violations = find_git_clean_violations(tmp_path)
    assert len(violations) == 2
    assert any("bad_str.py" in v for v in violations)
    assert any("bad_list.py" in v for v in violations)


def test_guardrail_catches_banned_dependencies_in_both_sections(
    tmp_path: Path,
) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text(
        """
[project]
name = "demo"
version = "0.1.0"
dependencies = ["requests>=2.31", "tree-sitter>=0.25"]

[dependency-groups]
dev = ["pytest", "PyYAML>=6.0", {include-group = "extra"}]
""",
        encoding="utf-8",
    )
    violations = find_banned_dependency_violations(pyproject)
    assert len(violations) == 2
    assert any("[project].dependencies" in v and "requests" in v for v in violations)
    assert any("[dependency-groups].dev" in v and "pyyaml" in v for v in violations)
