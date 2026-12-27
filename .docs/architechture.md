# **ScopeGuard \- Technical Architecture Specification**

**Implementation Blueprint & Agent Build Contract (v1.2 — Professor-Feedback Aligned)**  
*Related Context Files: See `.docs/engineering_rules.md` for hard engineering constraints and bans, and `.docs/context.md` for project overview, motivation, comparison with existing tools, and v1 non-goals.*

# **1\. System Mental Model & Distribution (CLI \+ Portable Agent Skill)**

ScopeGuard is a local, offline static code-change and blast-radius verification engine acting as a **deterministic verification and rollback gate**. It is NOT a web application and makes zero LLM API calls inside its core engine. It consists of two decoupled local components:

1. **Deterministic Python CLI (`scopeguard`):** Reads local Git state and source files, runs AST, dependency-graph, Git-history, and BM25 analysis offline, and prints strict JSON to `stdout`.  
2. **Portable Agent Skill Contract (`src/scopeguard/assets/SKILL.md`):** A Markdown instruction file bundled inside the Python package and installed into Antigravity, Claude Code, Codex, or Cursor. It tells the IDE agent how to minimize edits upfront, when to invoke the CLI, how to loop silently on failures, and how to summarize results to the developer.

## **Packaging & Zero-Friction Install**

* Installed globally in an isolated environment via `uv tool install` (with `pipx` fallback) so `scopeguard` runs from any Python or TypeScript repository without touching that project's own dependencies.  
* `SKILL.md` MUST live inside `src/scopeguard/assets/SKILL.md` and be included as package data in `pyproject.toml`, loaded at runtime via `importlib.resources.files("scopeguard.assets").joinpath("SKILL.md")` so global `uv tool install` wheels never fail with `FileNotFoundError`.  
* Users wire their IDE in one command via `scopeguard init --ide {antigravity|claude|codex|cursor|kimi|gemini|generic} [--global] [--dest PATH]`, using pure Python `pathlib` and `shutil`. Default target paths:  
  * `antigravity`: `.agents/skills/scopeguard/SKILL.md` (workspace) or `~/.gemini/config/skills/scopeguard/SKILL.md` (`--global`)  
  * `claude`: `.claude/skills/scopeguard/SKILL.md` (workspace) or `~/.claude/skills/scopeguard/SKILL.md` (`--global`)  
  * `codex`: `.agents/skills/scopeguard/SKILL.md` (workspace) or `~/.agents/skills/scopeguard/SKILL.md` (`--global`)  
  * `cursor`: `.cursor/skills/scopeguard/SKILL.md` (workspace) or `~/.cursor/skills/scopeguard/SKILL.md` (`--global`)  
  * `kimi`: `.kimi-code/skills/scopeguard/SKILL.md` (workspace) or `~/.kimi-code/skills/scopeguard/SKILL.md` (`--global`)  
  * `gemini`: `.agents/skills/scopeguard/SKILL.md` (workspace) or `~/.gemini/skills/scopeguard/SKILL.md` (`--global`)  
  * `generic`: `.agents/skills/scopeguard/SKILL.md` (workspace) or `~/.agents/skills/scopeguard/SKILL.md` (`--global`)  
  * `--dest PATH` overrides the target path directly if an IDE uses a custom skills directory.

## **End-to-End Execution Loop**

3. Before editing code, the IDE agent follows the lightweight Pre-Edit Minimalism block in `SKILL.md` and runs `scopeguard checkpoint` to capture a Git state snapshot.  
4. After applying edits, the agent runs `scopeguard check --task "USER_PROMPT" [--mode preventive|cleanup]`.  
5. If the CLI exits `0` (pass), the agent finishes and writes a concise plain-English summary to the developer.  
6. If the CLI exits `2` (block), the agent reads the internal JSON violations (`file:line`), fixes them silently, and retries — **strictly capped at 3 attempts**.  
7. If attempt 3 still fails, the agent runs `scopeguard rollback` to restore the clean checkpoint and reports a short plain-English blocker.  
8. If the CLI exits `1` (internal tool error), it **fails closed** — never silently passes — and preserves or restores the clean checkpoint.

## **Core Scope (Must-Have) vs. Extended Modules (Phased Delivery)**

* **Core Must-Have (MVP Milestone — Phases 0–1 & CLI Core):** Python Tree-sitter frontend & Unified IR, Git checkpoint \+ uncommitted-work-safe atomic rollback \+ rollback audit log, SQLite WAL content-addressed cache, incremental dependency graph (Reverse BFS, PageRank, Top-K heap), offline Git miner \+ BM25 scope alignment, Stage A–D verifiers with developer review/override controls, and strict JSON CLI \+ `SKILL.md` loop.  
* **Extended Modules (Phase 2–3 Additions):** TypeScript/JS/TSX Tree-sitter frontend, Two-Tier `/scopeguard audit` hygiene scanner, standalone offline `--html` interactive SVG blast-radius & radar report, 30-second `examples/` demo fixture, and automated mutation \+ real AI-diff benchmark suite.

# **2\. Tech Stack & Packaging**

* **Runtime & Packaging:** **Python 3.11+** (`requires-python = ">=3.11"`), managed via `uv` (`pyproject.toml` \+ `uv.lock` \+ synced `requirements.txt` at repo root for pip/venv compatibility), exposing a single global console entry point: `scopeguard = "scopeguard.cli.main:main"`.  
* **CLI Parsing:** Python standard library **`argparse`** ONLY (locked to avoid 150-250ms startup latency from heavy third-party CLI frameworks on Windows, protecting the **sub-500ms p95 latency target**).  
* **Config File:** Optional `.scopeguard.toml` parsed via Python 3.11 standard library **`tomllib`** (zero extra dependencies). Supported keys: `allow_paths: list[str]`, `deny_paths: list[str]`, `warn_only_rules: list[str]`, `disabled_rules: list[str]`, `max_hops: int = 3`, `cochange_threshold: float = 0.50`, `min_cochange_commits: int = 3`, `top_k: int = 5`, `bm25_drift_ratio: float = 0.15`, `bloat_min_loc: int = 40`, `bloat_nesting_delta: int = 2`, `bloat_abs_nesting: int = 5`, `blast_warn_callers: int = 5`, `blast_block_callers: int = 3`.  
* **Parsing:** `tree-sitter` (v0.25+ API strictly using `Query(language, source)` and `QueryCursor` — NEVER the removed `Language.query()` method), `tree-sitter-python`, and `tree-sitter-typescript`.  
* **Storage:** Python built-in `sqlite3` in WAL (Write-Ahead Logging) mode — zero external database servers.  
* **Testing:** `pytest` for unit, integration, and mutation tests.  
* **Hard Bans & Constraints:** Enforced in `.docs/engineering_rules.md` and verified by `tests/test_guardrails.py`.

# **3\. Repository Layout & Strict One-Way Layer Rules**

The codebase is a 5-layer one-way pipeline. Lower layers MUST NEVER import from higher layers. Only `src/scopeguard/parsers/` is permitted to import `tree_sitter`. Only `src/scopeguard/git_ops/` and `src/scopeguard/history/` are permitted to invoke `subprocess` for Git commands.  
Pipeline flow:

```
[1. CLI & Git Ops] -> [2. Parsers & Unified IR] -> [3. Storage, Graph & History]
                                                                 |
[5. Report & SKILL.md] <- [4. Verifiers & /audit Engine] --------+
```

Target directory layout:

```
scopeguard/
├── .github/                     # CI guardrails & CODEOWNERS
│   ├── CODEOWNERS
│   └── workflows/ci.yml
├── pyproject.toml
├── requirements.txt             # Synced dependency lock for pip/venv setups
├── .docs/                       # Agent context memory (excluded from runtime code scanning)
│   ├── engineering_rules.md     # Hard engineering constraints read by Antigravity on all laptops
│   ├── architecture.md          # This technical architecture specification
│   ├── context.md               # Project overview, why we build it, do's/don'ts, non-goals
│   └── tasks/                   # Per-member day-wise build tasks
├── src/scopeguard/
│   ├── __init__.py
│   ├── assets/
│   │   └── SKILL.md             # Packaged inside wheel; installed via `scopeguard init`
│   ├── cli/                     # argparse router (init, checkpoint, check, audit, rollback)
│   ├── git_ops/                 # Diff parser, clean/dirty checkpoint, atomic rollback
│   ├── ir/                      # Frozen dataclasses: Unified IR, ChangedFile, Rule IDs, CheckOutput
│   ├── parsers/                 # Python & TS/TSX Tree-sitter frontends + import resolver
│   ├── storage/                 # SQLite WAL cache (.scopeguard/cache.db) keyed by Git blob SHA
│   ├── graph/                   # Incremental delta patcher, Reverse BFS, PageRank, Top-K heap
│   ├── history/                 # Offline git log miner (churn, bugs, co-change) + BM25 scorer
│   ├── verifiers/               # 5 core diff gates + fail-fast orchestrator + confidence weights
│   ├── audit/                   # Two-tier /scopeguard audit (Tier 1 rule registry, Tier 2 routes)
│   └── report/                  # Machine JSON builder + standalone --html graph/radar exporter
├── examples/                    # 30-second pre-mutated demo fixture for instant --html testing
├── benchmarks/                  # 15-20 OSS commits, 10-15 real AI diffs, mutators, baseline
└── tests/                       # Unit, edge-case, and integration test suite (pytest)
```

**Cross-Platform Path Normalization Rule:** Every `file_path`, `SymbolNode.id`, `ReferenceEdge`, `ChangedFile`, and SQLite key MUST be stored as a POSIX repo-relative path (`Path.as_posix()`, forward slashes `/`, no leading `./`) so Windows and Linux/macOS produce identical cache hits and graph edges.

# **4\. Core Data Contracts (`src/scopeguard/ir/`)**

All cross-module communication MUST use these **frozen Python dataclasses (@dataclass(frozen=True))** rather than untyped dictionaries.

## **Unified Intermediate Representation (Compiler Frontend Output)**

* **SymbolNode:** `id: str` (`posix_filepath::scope::name`), `name: str`, `kind: Literal["repository", "package", "file", "text_file", "class", "function"]`, `file_path: str`, `start_line: int`, `end_line: int`, `loc: int`, `max_nesting: int`, `is_public: bool`, `signature_hash: str`.  
* **ReferenceEdge:** `source_id: str`, `target_id: str`, `kind: Literal["contains", "calls", "imports", "extends"]`, `confidence: float` (`1.0` statically resolved, `0.3` dynamic or unresolved).  
* **GuardNode:** `file_path: str`, `parent_symbol_id: str`, `kind: Literal["null_check", "auth_check", "try_except", "type_guard", "validation"]`, `line: int`.  
* **AssertionNode:** `file_path: str`, `parent_symbol_id: str`, `kind: Literal["assert", "expect", "pytest_raises", "skip_marker", "ignore_comment"]`, `line: int`, `raw_tag: str`.  
* **FileIR (Parser Output Container):** `file_path: str`, `blob_sha: str`, `language: Literal["python", "typescript", "tsx", "javascript", "jsx"]`, `symbols: tuple[SymbolNode, ...]`, `edges: tuple[ReferenceEdge, ...]`, `guards: tuple[GuardNode, ...]`, `assertions: tuple[AssertionNode, ...]`.

## **Git Diff Glue Contract (`git_ops/` to `verifiers/`)**

* **ChangedFile:** `file_path: str`, `status: Literal["added", "modified", "deleted", "renamed"]`, `old_path: str | None`, `old_blob_sha: str | None`, `new_blob_sha: str | None`, `old_content: str | None`, `new_content: str | None`, `added_lines: int`, `deleted_lines: int`.

## **Canonical Rule ID Registry (`src/scopeguard/ir/rules.py`)**

All verifiers, audit rules, tests, and benchmarks MUST reference these exact rule IDs:

* **Stage A (AST Integrity):** `SG-ASSERT-DEL`, `SG-ASSERT-SKIP`, `SG-GUARD-DEL`, `SG-SUPPRESS-ADD`  
* **Stage B (Structural Bloat):** `SG-DEAD-HELPER`, `SG-BLOAT-COMPLEXITY`  
* **Stage C (Scope Alignment):** `SG-SCOPE-POLICY`, `SG-SCOPE-DRIFT`, `SG-PUBLIC-SIG-CHANGE`  
* **Stage D (Blast Radius & Co-Change):** `SG-BLAST-RADIUS`, `SG-COCHANGE-MISS`  
* **Audit Tier 1:** `SG-AUDIT-SECRET`, `SG-AUDIT-ENV-IGNORE`, `SG-AUDIT-SQLI`, `SG-AUDIT-XSS-EVAL`, `SG-AUDIT-PROTO-POLLUTION`, `SG-AUDIT-JWT-COOKIE`, `SG-AUDIT-WEAK-RAND`, `SG-AUDIT-MASS-ASSIGN`, `SG-AUDIT-CORS-DEBUG`, `SG-AUDIT-UNPINNED-DEP`  
* **Audit Tier 2:** `SG-AUDIT-ROUTE-SURFACE`

## **Internal Machine Violation & CLI Output Contract (`stdout` JSON)**

Strictly consumed by the IDE agent (never dumped raw to the human developer):

* **Violation:** `rule_id: str`, `severity: Literal["BLOCK", "WARN"]`, `file_path: str`, `line: int`, `symbol: str`, `message: str`, `suggested_action: str`.  
* **AuditRouteFinding (Tier 2 `/scopeguard audit`):** `file_path: str`, `line: int`, `http_method: str`, `route_path: str`, `handler_symbol: str`, `missing_checks: tuple[str, ...]` (values from `"auth"`, `"validation"`, `"rate_limit"`, `"ownership_check"`).  
* **CheckOutput (serialized to `stdout` JSON):**  
  * `status: Literal["PASS", "BLOCK"]`  
  * `exit_code: Literal[0, 1, 2]`  
  * `mode_hint: Literal["preventive", "cleanup"]`  
  * `violations: list[Violation]` (**Top-K highest-severity violations, default K=5**, extracted via bounded Min-Heap so the agent context window is never flooded)  
  * `route_findings: list[AuditRouteFinding]` (populated during `audit` runs)  
  * `metrics: dict[str, float | int]` (impacted\_nodes, max\_pagerank, bloat\_ratio, missing\_cochanges, dynamic\_ratio, elapsed\_ms — strictly for internal telemetry and `--html` rendering, explicitly marked non-user-facing in `SKILL.md`)

# **5\. Module-by-Module Implementation Specification**

## **Layer 1: CLI & Git Safety (`cli/`, `git_ops/`)**

* **Subcommands & Exit Codes:**  
  * **Uncommitted Work Protection Guarantee & Rollback Safety:** To protect the developer's existing work, checkpointing captures staged and unstaged tracked changes via `git stash create` (an unreachable snapshot commit that **never pollutes git stash list**). Rollback restores `HEAD_REF` and reapplies the snapshot via `git stash apply --index REF`, preserving every uncommitted tracked edit. Pre-existing untracked files recorded at checkpoint in `preexisting_untracked` are strictly preserved—only newly created untracked files added after checkpointing are purged. Discarded edits are saved to `.scopeguard/rollback_patches/` with an audit record appended to the **Append-Only Rollback Audit Log (.scopeguard/rollback\_log.jsonl)** so **nothing is ever lost silently**.  
  * `scopeguard init --ide {antigravity|claude|codex|cursor|kimi|gemini|generic} [--global] [--dest PATH]`: installs `SKILL.md` from `importlib.resources` into the target IDE path. Exits `0` on success, `1` on error.  
  * `scopeguard checkpoint`: captures `HEAD` SHA (`git rev-parse HEAD`), runs `git stash create`, and lists pre-existing untracked files (`git ls-files --others --exclude-standard`), always excluding `.scopeguard/`.  
    * If `git stash create` returns empty output (clean tracked working tree), writes `{"kind": "head", "ref": "HEAD_SHA", "preexisting_untracked": [...]}` to `.scopeguard/checkpoint.json`.  
    * If `git stash create` returns a commit SHA (dirty tracked working tree), writes `{"kind": "stash", "ref": "STASH_SHA", "head_ref": "HEAD_SHA", "preexisting_untracked": [...]}`.  
  * `scopeguard check --task "TEXT" [--mode preventive|cleanup] [--fail-fast] [--explain] [--allow-rule RULE_ID --override-reason "TEXT"] [--html out.html]`: builds `list[ChangedFile]` comparing working tree against active checkpoint ref (or `HEAD`), fetching `old_content` via `git show REF:PATH` and `new_blob_sha` via `git hash-object`. `--explain` prints human-readable diagnostics to `stderr` (keeping `stdout` strictly valid JSON). `--allow-rule` logs intentional bypass events with reasons to `.scopeguard/override_log.jsonl`. Always ignores `.scopeguard/` and `.docs/`. Exits `0` (pass), `2` (any `BLOCK` violation), `1` (internal error).  
  * `scopeguard audit [--path .] [--html out.html]`: runs the Two-Tier repository hygiene scanner. Exits `2` if any Tier 1 `BLOCK` violation is detected, `0` if clean or only Tier 2 advisory `route_findings` / `WARN` items exist, `1` on internal error.  
  * `scopeguard rollback [--log]`: saves the discarded diff to `.scopeguard/rollback_patches/<timestamp>.patch`, appends an audit event to `.scopeguard/rollback_log.jsonl`, restores tracked files from `.scopeguard/checkpoint.json` (`git restore --staged --worktree --source REF .` for `"head"`, or `git reset --hard HEAD_REF` followed by `git stash apply --index REF` for `"stash"`), and deletes ONLY newly added untracked files while preserving `preexisting_untracked`, `.scopeguard/`, and `.docs/`. When invoked with `--log`, displays previous rollback history and patch recovery paths.  
* **Subprocess Safety:** Every Git command MUST pass an explicit argument list (`subprocess.run(["git", ...], shell=False, capture_output=True, text=True, timeout=10)`) and raise structured errors on failure.

## **Layer 2: Compiler Frontends & Import-Aware Resolver (`parsers/`)**

* **Frontends:**  
  * `python_parser.py` parses `.py` files using `tree_sitter_python.language()`.  
  * `ts_parser.py` routes `.ts` and `.js` files to `tree_sitter_typescript.language_typescript()`, and `.tsx` and `.jsx` files to `tree_sitter_typescript.language_tsx()`.  
  * Both return a `FileIR` containing normalized POSIX paths and the 4 Unified IR dataclasses.  
* **Import-Aware Symbol Resolution (`resolver.py`):**  
  * Parses import statements (`from auth.jwt import verify as v`, `import { validate } from "../utils/auth"`), resolves relative module paths against repository root, and maintains a per-file lexical alias table.  
  * Resolves call sites (`v(...)`, `self.validate(...)`, `auth.validate(...)`) to fully qualified `SymbolNode.id`s before emitting `ReferenceEdge`s.  
  * Prevents false-positive name collisions when multiple files define common names like `validate()`, `init()`, or `save()`.  
  * Tags unresolved or dynamic calls (`getattr`, `eval`, dynamic `import()`) with `confidence=0.3` instead of guessing arbitrary targets.

## **Layer 3: Storage, Graph & History (`storage/`, `graph/`, `history/`)**

* **Content-Addressed SQLite WAL Cache (`storage/cache.py`, path `.scopeguard/cache.db`):**  
  * Initializes connection with `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, and `PRAGMA foreign_keys=ON;`. All updates run inside atomic transactions so `Ctrl+C` never leaves corrupted state.  
  * Required tables and indexes:  
    * `file_blobs(file_path TEXT PRIMARY KEY, blob_sha TEXT NOT NULL, parsed_at REAL NOT NULL)`  
    * `ir_symbols(blob_sha TEXT NOT NULL, symbol_id TEXT NOT NULL, name TEXT, kind TEXT, file_path TEXT, start_line INT, end_line INT, loc INT, max_nesting INT, is_public INT, signature_hash TEXT, PRIMARY KEY (blob_sha, symbol_id))`  
    * `ir_edges(blob_sha TEXT NOT NULL, source_id TEXT, target_id TEXT, kind TEXT, confidence REAL)` plus `CREATE INDEX idx_ir_edges_blob ON ir_edges(blob_sha)`  
    * `ir_guards(blob_sha TEXT NOT NULL, file_path TEXT, parent_symbol_id TEXT, kind TEXT, line INT)` plus `CREATE INDEX idx_ir_guards_blob ON ir_guards(blob_sha)`  
    * `ir_assertions(blob_sha TEXT NOT NULL, file_path TEXT, parent_symbol_id TEXT, kind TEXT, line INT, raw_tag TEXT)` plus `CREATE INDEX idx_ir_assertions_blob ON ir_assertions(blob_sha)`  
    * `git_cochange(file_a TEXT, file_b TEXT, co_count INT, total_a INT, total_b INT, PRIMARY KEY (file_a, file_b))`  
    * `git_file_stats(file_path TEXT PRIMARY KEY, churn_ratio REAL, bug_commits INT, last_commit_sha TEXT)`  
    * `violation_history(rule_id TEXT, file_path TEXT, count INT, last_seen REAL, PRIMARY KEY (rule_id, file_path))`  
  * Cache key lookup uses Git blob SHAs (`git ls-tree` / `git hash-object`) rather than file modification timestamps. Unchanged files skip re-parsing in O(1) time across branch switches and rebases.  
* **Incremental Graph Engine (`graph/`):**  
  * Models six node kinds (`repository`, `package`, `file`, `text_file`, `class`, `function`) with `contains`, `calls`, `imports`, and `extends` edges.  
  * **Delta Patcher:** On incremental runs, removes edges/nodes only for modified `file_path`s and inserts their updated `FileIR` in O(delta V \+ delta E).  
  * **Bounded Reverse BFS:** Starts from modified `SymbolNode`s and walks incoming reference edges backward up to `max_depth=3` hops while tracking a `visited` set (guarantees termination on mutual recursion or cycles).  
  * **Converging PageRank:** Runs Power Iteration with damping factor `d=0.85`, convergence tolerance `epsilon=1e-6`, and hard iteration cap `max_iter=50`.  
  * **Bounded Min-Heap (`heapq`):** Used strictly for O(N log K) Top-K extraction: Top-K highest-PageRank impacted callers and Top-K highest-severity violations (`K=5` default).  
* **Offline Git Miner & BM25 (`history/`):**  
  * **Git Miner (`git_miner.py`):** Incrementally scans `git log` from `last_commit_sha` to compute relative Code Churn (cumulative changed lines divided by current file length) and conventional-commit Bug Frequency (commits matching `fix|bug|hotfix|revert`). Applies the ROSE bulk-commit filter (skips mega-commits touching \>30 files) before computing pairwise co-change coupling (`co_count / total_a` \> 0.50 with minimum commit support \>= 3 to eliminate small-sample noise). Newly added files cleanly bypass historical churn and bug scoring (cold-start safe).  
  * **BM25 Lexical Scorer (`bm25.py`):** Tokenizes `--task` and repository terms (splitting `camelCase`, `PascalCase`, and `snake_case` identifiers) and scores modified file paths, AST symbol names, and recent commit messages offline in microseconds with zero API calls.

## **Layer 4: Verification Gates & Two-Tier Audit (`verifiers/`, `audit/`)**

* **Cheapest-First Verification Pipeline (`verifiers/`):**  
  * **Stage A — Fast AST Integrity (Before vs. After `FileIR`):**  
    * Compares **before\_ir vs. after\_ir** (parsed from `ChangedFile.old_content` and `new_content`), ensuring pre-existing legacy code debt is never penalized.  
    * Emits `BLOCK` on deleted assertions (`SG-ASSERT-DEL`), newly added skip markers (`SG-ASSERT-SKIP`), stripped safety guards (`SG-GUARD-DEL`), and newly injected suppressions (`SG-SUPPRESS-ADD`: `@ts-ignore`, `@ts-expect-error`, `# type: ignore`, `# noqa`).  
    * If `--fail-fast` is set and any `BLOCK` triggers here, short-circuit immediately before heavier stages.  
  * **Stage B — Structural Bloat:**  
    * `SG-BLOAT-COMPLEXITY`: flags when a modified or added function has at least 40 net added LOC AND `max_nesting` increases by at least 2 (or total `max_nesting` reaches 5 or higher).  
    * `SG-DEAD-HELPER`: flags newly added private/internal helper functions with zero incoming call references in the updated graph.  
  * **Stage C — Scope Alignment:**  
    * `SG-SCOPE-POLICY`: enforces explicit `allow_paths` / `deny_paths` globs from optional `.scopeguard.toml`.  
    * `SG-SCOPE-DRIFT`: flags modified files whose BM25 score against `--task` is `0.0` (or below the configured `bm25_drift_ratio`, default 15% of the top-scoring modified file), with an automatic **matching test-file stem exemption** (e.g., `test_<stem>.py`, `<stem>.test.ts`) so valid test updates are never flagged as drift.  
    * `SG-PUBLIC-SIG-CHANGE`: detects modified `signature_hash` on public symbols outside the task scope.  
  * **Stage D — Blast Radius & Co-Change:**  
    * `SG-BLAST-RADIUS`: emits `WARN` when Bounded Reverse BFS (up to 3 hops) finds 5 or more impacted callers or max caller PageRank at least `0.15`; emits `BLOCK` when a public signature changes (`SG-PUBLIC-SIG-CHANGE`) AND Reverse BFS finds 3 or more impacted downstream callers.  
    * `SG-COCHANGE-MISS`: emits `WARN` or `BLOCK` when a companion file with historical co-change coupling meeting **\>= 3 commits and \> 50% coupling** is missing from `ChangedFile`s.  
  * **Graceful Degradation:** When modified files have a high dynamic-dispatch ratio (average outgoing/incoming edge confidence below 0.5), downgrades `SG-BLAST-RADIUS` blocks to `WARN` and relies on Stage A AST integrity and Git co-change history to prevent false alarms.  
  * **Recurring-Mistake Memory:** Logs triggered rules into `violation_history` in SQLite so repeated agent mistakes on the same file append a brief 1-line recurring-pattern hint to `suggested_action`.  
  * **False-Alarm Control, Threshold Selection & Developer Overrides:**  
    1. **Threshold Heuristics & Calibration:** All rules are grounded in software engineering heuristics to avoid penalizing legitimate multi-file work: AST diffing isolates only new diff deltas, companion tests are exempted by file stem, co-change requires support from at least 3 historical commits, and bloat requires simultaneous net LOC (\>= 40\) and nesting delta (\>= \+2). Defaults are **empirically calibrated via threshold sensitivity sweeps** across benchmark commits to drive false-positive rates toward zero.  
    2. **Transparent Diagnostic Review:** Developers can inspect every decision via `--explain` (human-readable diagnostic terminal breakdown) or `--html` to inspect exact AST differences, BM25 scores, and reverse call chains.  
    3. **Policy Configuration:** Teams configure project rules in `.scopeguard.toml` using `warn_only_rules` or `disabled_rules` without code alterations.  
    4. **Audited One-Time CLI Override:** Legitimate intentional changes can be bypassed once using `--allow-rule ... --override-reason`. A mandatory reason string is enforced and logged to `.scopeguard/override_log.jsonl` for team visibility.  
    5. **Scoped Inline Exceptions:** Granular line-level waivers are permitted via `# scopeguard: ignore RULE_ID reason="..."`, explicitly requiring rationale and kept distinct from banned raw blanket suppressions.  
* **Two-Tier `/scopeguard audit` Engine (`audit/`):**  
  * **Tier 1 — Deterministic AST & Config Rule Registry (`audit/registry.py, tier1_security.py, tier1_auth_config.py, Zero LLM`):**  
    6. `SG-AUDIT-SECRET` & `SG-AUDIT-ENV-IGNORE`: Exposed API keys, known secret prefixes (`sk-`, `AKIA`, `ghp_`), hardcoded credentials, and `.env` files missing from `.gitignore`.  
    7. `SG-AUDIT-SQLI`: Raw string interpolation or concatenation inside SQL/NoSQL query calls (`.execute()`, `.query()`, raw template literals).  
    8. `SG-AUDIT-XSS-EVAL` & `SG-AUDIT-PROTO-POLLUTION`: Unsafe XSS/eval sinks (`dangerouslySetInnerHTML`, `innerHTML`, `eval()`, `new Function()`) and unguarded recursive object merges touching `__proto__` or `constructor`.  
    9. `SG-AUDIT-JWT-COOKIE`: Weak JWT and cookie flags (`verify=False`, `algorithms=["none"]`, missing token expiration, session cookies missing `HttpOnly` or `Secure`).  
    10. `SG-AUDIT-WEAK-RAND`: Non-cryptographic `Math.random()` or Python `random` used inside auth, session, OTP, or reset scopes instead of `crypto` or `secrets`.  
    11. `SG-AUDIT-MASS-ASSIGN`: Raw `req.body` or `**request.json` spread directly into ORM `.create()` or `.update()` calls without an allowlist.  
    12. `SG-AUDIT-CORS-DEBUG` & `SG-AUDIT-UNPINNED-DEP`: Wildcard `CORS("*")` combined with credentials, `DEBUG=True` in production configs, `verify=False` in outbound HTTP clients, and unpinned (`*`/`latest`) dependency versions.  
  * **Tier 2 — AST-Guided Route Surface Extractor (`tier2_routes.py`, `SG-AUDIT-ROUTE-SURFACE`):**  
    * Extracts API route handlers across FastAPI/Flask (`@app.get`/`post`/`put`/`delete`), Express/Fastify (`router.*`, `app.*`), and Next.js (`route.ts`).  
    * Emits `AuditRouteFinding` records for endpoints missing auth middleware, schema input validation (`Zod`, `Pydantic`, `Joi`), rate-limiting middleware on auth/OTP routes, or ownership checks on handlers accepting resource IDs (`:id`, `user_id`, `order_id`), handing only those exact risky routes to the IDE agent for focused review.

## **Layer 5: Reporting & `SKILL.md` Contract (`report/`, `assets/`)**

* **Machine JSON Formatter (`report/json_formatter.py`):** Emits compact `CheckOutput` JSON with Top-K violations and repair coordinates strictly for agent consumption.  
* **Standalone `--html` Exporter (`report/html_exporter.py`):** Generates a single self-contained static HTML file (inline SVG \+ vanilla JS, zero external CDN dependencies) visualizing the interactive 3-hop blast-radius graph and a multi-axis radar chart of raw metrics for code reviews and live demos.  
* **Agent Skill Contract (`src/scopeguard/assets/SKILL.md` ):** Must remain compact and composable standalone or alongside prompt-based skills (such as Ponytail), containing three strict sections:  
  2. **Pre-Edit Minimalism (10-15 lines):** Reuse existing repo helpers and standard library before adding new abstractions or dependencies; touch only task-scoped files; never weaken existing guards, validation, or test assertions.  
  3. **Checkpoint & Circuit Breaker Loop:** Enforce `scopeguard checkpoint` before editing, `scopeguard check --task "..."` after editing, silent repair up to 3 attempts max, and `scopeguard rollback` if attempt 3 still exits `2`.  
  4. **Two-Layer Zero-Slop UX:** Never print raw terminal JSON, file:line dumps, rule codes, emojis, checkmarks, or internal percentages to the user. In Preventive mode, output a concise plain-English summary of what was implemented. In Cleanup mode, explain conceptually in plain technical prose what unnecessary complexity or out-of-scope edits were removed.

# **6\. Automated Mutation Benchmark & Demo Fixture (`benchmarks/`, `examples/`)**

* **Benchmark Dataset (`benchmarks/`):** **15-20 real, clean Git commits** sampled from open-source Python and TypeScript repositories.  
* **Programmatic Mutators (`benchmarks/mutators.py`):** Injects 5 controlled AI failure modes into clean commits:  
  5. Delete a test assertion (`assert` / `expect`) \-\> expects `SG-ASSERT-DEL`.  
  6. Strip a null or authorization guard (`if`) \-\> expects `SG-GUARD-DEL`.  
  7. Inject a 35-line unreferenced dead helper function \-\> expects `SG-DEAD-HELPER`.  
  8. Modify an unrelated file outside the commit's task description \-\> expects `SG-SCOPE-DRIFT`.  
  9. Drop a historically coupled co-change companion file \-\> expects `SG-COCHANGE-MISS`.  
* **Real AI-Generated Code Changes Track:** Evaluates ScopeGuard against **10-15 real coding-agent diffs** generated during representative feature and bug-fix coding tasks, hand-labeled across scope drift, bloat, weakened checks, or omitted companion files to capture organic LLM behavior alongside programmatic mutations.  
* **Simple Baseline Comparison (standard linter \+ naive diff-size heuristic):** Benchmarks ScopeGuard directly against a baseline combining standard static analysis (Ruff/ESLint) with raw diff-size and line-count heuristics to isolate the exact accuracy and safety improvements gained from IR diffing, call-graph blast radius, co-change coupling, and BM25 alignment.  
* **Metrics Reported (`benchmarks/runner.py`):** **Precision, Recall, False-Positive Rate (FPR), and p95 latency** in milliseconds. Engineering latency target is under 500ms incremental; never publish or hardcode unmeasured numbers.  
* **30-Second Demo Fixture (`examples/`):** Ships one small self-contained pre-mutated sample repository/commit so any user or evaluator can run `scopeguard check --html` and inspect the interactive blast-radius graph immediately without risking their own repository.

