# **ScopeGuard — Engineering Rules & Workplace Workflow (`.docs/engineering_rules.md`)**

*Related Context Files: See `.docs/architecture.md` for technical architecture and module contracts, and `.docs/context.md` for project overview, motivation, comparison with existing tools, and v1 non-goals.*

# **1\. Core Architectural & Code Quality Rules**

Every pull request and every agent-assisted edit MUST obey these rules without exception:

1. **Strict 5-Layer One-Way Imports:**  
   * Pipeline order: `[1. CLI & Git Ops] -> [2. Parsers & Unified IR] -> [3. Storage, Graph & History] -> [4. Verifiers & /audit Engine] -> [5. Report & SKILL.md]`.  
   * Lower layers MUST NEVER import from higher layers.  
2. **Frozen Data Contracts (`src/scopeguard/ir/`):**  
   * All cross-module payloads (`SymbolNode`, `ReferenceEdge`, `GuardNode`, `AssertionNode`, `FileIR`, `ChangedFile`, `Violation`, `AuditRouteFinding`, `CheckOutput`) MUST use `@dataclass(frozen=True)`.  
   * All verifiers, audit rules, tests, and benchmarks MUST reference canonical rule IDs from `src/scopeguard/ir/rules.py` — never hardcode ad-hoc rule strings.  
   * Never modify frozen `ir/` contracts without explicit Tech Lead approval.  
3. **Cross-Platform POSIX Path Normalization:**  
   * Every `file_path`, `SymbolNode.id`, `ReferenceEdge`, `ChangedFile`, and SQLite key MUST be stored as a POSIX repo-relative path (`Path.as_posix()`, forward slashes `/`, no leading `./`) so Windows and Linux/macOS produce identical cache hits and graph edges.  
4. **Content-Addressed SQLite WAL Cache:**  
   * Cache entries in `.scopeguard/cache.db` MUST be keyed by Git blob SHA (`git ls-tree` / `git hash-object`), never by file modification timestamps.  
   * Always initialize SQLite with `PRAGMA journal_mode=WAL;`, `PRAGMA synchronous=NORMAL;`, and `PRAGMA foreign_keys=ON;` and wrap writes in atomic transactions.  
5. **Strict Output Streams & Exit Codes:**  
   * `stdout` is strictly reserved for parseable UTF-8 JSON (zero banners, debug prints, ANSI color codes, emojis, or decorative checkmarks).  
   * Human-readable diagnostics (`--explain`) and error messages MUST go strictly to `stderr`.  
   * Exit codes are locked: `0` (PASS), `2` (BLOCK violation), `1` (internal tool error — always fail closed, never silently pass).  
6. **Subprocess & Git Safety:**  
   * Only `src/scopeguard/git_ops/` and `src/scopeguard/history/` may invoke `subprocess` for Git commands.  
   * Every `subprocess.run()` call MUST pass an explicit argument list (`shell=False`), `capture_output=True`, `text=True`, and `timeout=10`, raising structured errors on failure.  
   * Rollback MUST protect pre-existing uncommitted tracked changes (via `git stash create` and `git stash apply --index`) and pre-existing untracked files (via `.scopeguard/checkpoint.json`), save discarded diffs to `.scopeguard/rollback_patches/`, and append to `.scopeguard/rollback_log.jsonl`.  
7. **Tree-sitter v0.25+ API Discipline:**  
   * Only `src/scopeguard/parsers/` may import `tree_sitter`.  
   * Strictly use `Query(language, source)` and `QueryCursor` — NEVER use the removed `Language.query()` method.  
8. **Mandatory Test Coverage:**  
   * Every new feature, rule, or bug fix MUST include automated `pytest` tests covering happy paths, failure/negative cases, and cross-platform/edge cases. Never fabricate test results or skip failing tests.

# **2\. Hard Bans (Enforced by CI in `tests/test_guardrails.py`)**

Do NOT introduce any of the following into `src/scopeguard/`:

* **No `git clean`:** Never run `git clean` (especially `git clean -fd`) anywhere in `src/`.  
* **No `shell=True`:** Never pass `shell=True` to `subprocess` anywhere in `src/`.  
* **No `tree_sitter` leaks:** Never import `tree_sitter` outside `src/scopeguard/parsers/`.  
* **No Web Frameworks:** Do not add FastAPI, Flask, Django, React, or Next.js as project dependencies (sample route snippets are allowed only as test/demo fixtures inside `tests/` or `examples/`).  
* **No LLM SDKs or Network Calls:** Do not add OpenAI, Anthropic, Google GenAI, LangChain, LiteLLM, `requests`, or `httpx`. The core engine MUST remain 100% offline with zero API costs.  
* **No Heavy CLI or Config Dependencies:** Do not add `typer`, `click`, `rich`, or `PyYAML`. Use Python 3.11+ standard library `argparse` and `tomllib` only (protecting the `<500ms` p95 latency target).  
* **No External Databases:** Use Python's built-in `sqlite3` only.  
* **No Dependency Drift:** Keep `pyproject.toml`, `uv.lock`, and root `requirements.txt` strictly synced whenever dependencies change.

# **3\. Workplace Git & Team Collaboration Flow (Zero-Conflict Rules)**

To prevent merge conflicts and broken builds across all four team members:

1. **Strict Module Ownership (`CODEOWNERS`):**  
   * Only edit files inside your assigned source and test folders.  
   * If you need a change in another teammate's module or in shared `src/scopeguard/ir/`, stop and coordinate with that owner / Tech Lead instead of editing their files directly.  
2. **Branch-Per-Task Workflow (Never Push Directly to `main`):**  
   * Exception: Day 1 initial repository bootstrap by the Tech Lead before branch protection is enabled.  
   * Before starting any task, sync your local `main` branch:  
     * `git checkout main`  
     * `git pull origin main`  
   * Create a clean, descriptive feature or fix branch for the current task:  
     * `git checkout -b feat/<your-name>-<short-topic>` (or `fix/<your-name>-<short-topic>`)  
3. **Small, Clean Commits:**  
   * Commit only files related to the current task. Never commit `.scopeguard/`, `.venv/`, `__pycache__/`, or temporary scratch files.  
4. **Pull Request & CI Gate:**  
   * Push your feature branch (`git push -u origin <branch-name>`) and open a Pull Request into `main`.  
   * Every PR MUST pass GitHub Actions CI (`uv run pytest` \+ `tests/test_guardrails.py`) and receive review before merging to `main`.  
   * Delete merged feature branches and pull updated `main` before starting the next task.

# **4\. Antigravity Agent Execution Protocol & Scope Lock**

Every teammate using Antigravity MUST follow this exact workflow so the human stays in control and nothing drifts out of scope:

1. **Read Context First:**  
   * Before proposing or writing code, inspect `.docs/engineering_rules.md`, `.docs/architecture.md`, `.docs/context.md`, and the relevant existing source files.  
2. **Strict Current-Task Scope Lock (No Jumping Ahead):**  
   * Work ONLY on the single task described in the user's active prompt.  
   * Do NOT assume, invent, or start next-day tasks, future-phase features, or unrelated refactors.  
   * Do NOT add or copy day-wise team schedules into this file or into code comments.  
3. **Plan \-\> Confirm \-\> Implement \-\> Verify:**  
   * **Step 1 (Plan):** Explain in clear, simple developer language which files will be created or modified, what each change does, and how it will be tested. Stop and wait for the developer's confirmation before creating or editing files.  
   * **Step 2 (Implement):** Write the smallest safe, clean implementation that satisfies the current task without over-engineering or touching unrelated files.  
   * **Step 3 (Verify):** Run `uv run pytest` (the relevant module tests plus `tests/test_guardrails.py`) and report actual observed results only.  
4. **Multi-Prompt Iteration Rule:**  
   * A single day's task will often take more than one prompt (for example, 1–3 back-and-forth prompts to fix edge cases, adjust behavior, or refine tests) before it is genuinely complete.  
   * Do NOT assume a day is finished after a single response. After each edit or fix, tell the developer clearly what is done and what still needs attention so they can decide whether to send another follow-up prompt or wrap up.  
5. **Mandatory Pre-Push & "Can We Call It a Day?" Summary:**  
   * Whenever a task appears complete — and ALWAYS before running `git push` — present a concise, beginner/intern-friendly status summary using this exact structure:  
     * **What Was Implemented / Changed:** Bullet list of exact files created or edited and what each one does in plain English.  
     * **Tests & Guardrails Verified:** Exact `pytest` commands run, number of tests passed/failed, edge cases covered, and confirmation that `tests/test_guardrails.py` is green.  
     * **Scope & Conflict Check:** Confirmation that only the current task's owned files were touched, no frozen contracts or teammates' folders were modified, and no next-day work was started.  
     * **Day-Completion Verdict:** Clearly state either **"Ready to push and call it a day"** (if all requirements and tests pass) or **"Not ready yet"** (listing the exact remaining items to fix first).  
6. **Human Approval Gate Before Push:**  
   * Never run `git push` automatically. Wait for the developer to review the Pre-Push Summary, compare it against their own goal for the day, and explicitly confirm before pushing to GitHub.

