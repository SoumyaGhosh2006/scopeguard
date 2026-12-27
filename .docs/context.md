# **ScopeGuard — Project Context, Boundaries & Non-Goals (`.docs/context.md`)**

*Related Context Files: See `.docs/architecture.md` for technical architecture, data contracts, and module specs, and `.docs/engineering_rules.md` for hard engineering rules, CI bans, Git workflow, and the Antigravity execution protocol.*

# **1\. What ScopeGuard Is & Why We Are Building It**

Modern AI coding agents write code rapidly, but routinely introduce silent regressions: modifying files outside the user's request, bloating small fixes with unnecessary abstractions and dead helpers, breaking downstream callers in shared modules, forgetting historically coupled companion files, and quietly deleting or weakening test assertions and safety guards to make builds pass.

Standard static linters only inspect single-file syntax and style, while cloud LLM PR reviewers run post-commit, incur API costs, are non-deterministic, and cannot safely roll back local edits.

ScopeGuard is an open-source, 100% offline local CLI (scopeguard) paired with a portable Agent Skill (SKILL.md) that acts as a deterministic pre-commit verification and rollback gate inside AI IDEs (Antigravity, Claude Code, Codex, Cursor, Kimi, Gemini). It captures an uncommitted-work-safe Git checkpoint before edits, deterministically verifies git diff in under 500ms incremental latency using Tree-sitter AST IR diffing, call-graph blast radius, Git co-change history, and offline BM25 lexical scoring, and silently loops up to 3 repair attempts before performing a logged atomic rollback if violations persist.

# **2\. Core Failure Modes Caught & Developer UX**

ScopeGuard catches five primary AI-coding failure modes automatically:

* **Scope Creep:** Files or public function signatures modified outside the requested task boundary.  
* **Structural Bloat:** Over-engineered edits combining high net added LOC (`>= 40`) with increased nesting depth (`>= +2` or `>= 5` total), plus newly introduced unreferenced private helpers.  
* **Downstream Blast Radius:** High-centrality shared functions or public signatures whose changes ripple across downstream callers (up to 3 hops via Reverse BFS weighted by PageRank).  
* **Missing Co-Changes:** Historically coupled companion files (`>= 3` shared commits and `> 50%` coupling, skipping `> 30`\-file bulk commits) forgotten in the current diff.  
* **Silent Safety Weakening:** Deleted or skipped test assertions, stripped null/auth/validation/try-except guards, and newly injected blanket suppressions (`# noqa`, `# type: ignore`, `@ts-ignore`).

**Two-Layer Zero-Slop UX:**

* **Internal Machine Layer (`stdout` JSON):** Exact `file:line` coordinates, canonical `SG-*` rule IDs, and Top-K (`K = 5`) violations are consumed strictly by the IDE agent for silent repair.  
* **Developer Layer (Plain English):** Developers never see raw terminal JSON, rule codes, emojis, checkmarks, or leaked internal percentages. In **Preventive** mode, the agent outputs a calm summary of what was implemented. In **Cleanup** mode, it explains conceptually what unnecessary complexity or out-of-scope edits were removed.  
* **Transparent Inspection & Overrides:** Developers can inspect decisions anytime via `scopeguard check --explain` (printed to `stderr`) or `--html report.html`, tune rules in `.scopeguard.toml` (`warn_only_rules`, `disabled_rules`), add reasoned inline waivers (`# scopeguard: ignore RULE_ID reason="..."`), or issue audited one-time CLI overrides (`--allow-rule` \+ `--override-reason` logged to `.scopeguard/override_log.jsonl`).  
* **Uncommitted-Work Protection:** Checkpointing uses invisible `git stash create` snapshots plus an untracked-file whitelist in `.scopeguard/checkpoint.json`. Every rollback saves a recovery patch in `.scopeguard/rollback_patches/` and logs the event to `.scopeguard/rollback_log.jsonl` (viewable via `scopeguard rollback --log`).

# **3\. Phased Scope Separation (Must-Have Core vs. Extended)**

* **Must-Have Core (MVP — Phases 0–2A):** Python Tree-sitter AST & Unified IR, uncommitted-work-safe Git checkpoint/rollback \+ rollback audit log, SQLite WAL content-addressed cache, incremental dependency graph (Reverse BFS, PageRank, Top-K heap), offline Git history miner \+ BM25 scope alignment, Stage A–D verifiers with developer override controls, and strict JSON CLI \+ portable `SKILL.md`.  
* **Extended Features (Phases 2B–3):** TypeScript/JavaScript/TSX Tree-sitter frontend, Two-Tier `/scopeguard audit` hygiene scanner (10 deterministic Tier 1 rules \+ Tier 2 API route surface extractor), standalone offline `--html` interactive SVG blast-radius & radar report, 30-second `examples/` demo workspace, and dual-track empirical benchmark (15–20 mutated OSS commits \+ 10–15 real AI-generated diffs vs. Simple Deterministic Baseline).

# **4\. Comparison with Existing Work & What Is New in ScopeGuard**

| Tool Category & Examples | Strengths | Gap for AI-Assisted Coding | ScopeGuard Advantage |
| :---- | :---- | :---- | :---- |
| **Static Linters & SAST** (Ruff, ESLint, Semgrep, SonarQube) | Fast single-file syntax, style, and pattern rules | Blind to task intent, multi-hop call-graph blast radius, Git co-change coupling, and deleted test assertions; no rollback loop | Diffs before/after Unified IR for silent safety weakening and fuses graph impact \+ Git history \+ BM25 scope checks |
| **Cloud AI PR Reviewers** (CodeRabbit, Copilot Review, Qodo) | Rich natural-language feedback on pull requests | Runs post-commit in the cloud, slower, non-deterministic, incurs API cost, and cannot atomically roll back local edits | 100% offline, deterministic, zero API cost, `<500ms` incremental checks running pre-commit inside the IDE loop |
| **Prompt-Only IDE Rules** (Cursor Rules, CLAUDE.md, Ponytail) | Encourages clean, minimal code upfront | Soft prompt instructions only; agents ignore guidance under long context and still delete guards or drift out of scope | Hard CLI exit codes (`0`/`2`/`1`), bounded 3-retry silent repair, and logged atomic rollback; composes cleanly with prompt rules |
| **Git Pre-Commit Hooks** (pre-commit, Husky) | Automates formatting and linting before commit | No checkpoint/rollback recovery, no PageRank blast radius, no co-change alerts; dumps raw noisy logs onto developers | Two-Layer zero-slop UX (JSON for agent, calm prose for developer) plus interactive offline `--html` report |

**What Is New in ScopeGuard:**

* Before-vs-after Unified IR diffing tailored specifically to AI failure modes (weakened guards, deleted assertions, dead helper bloat) while ignoring pre-existing legacy debt.  
* Offline AST \+ Dependency Graph \+ Git History \+ BM25 fusion in under 500ms incremental runtime via Git-blob content-addressed SQLite WAL caching.  
* Closed-loop uncommitted-work-safe checkpoint, bounded 3-retry repair, and logged rollback governance paired with audited developer overrides.  
* Dual-track empirical validation (programmatic OSS commit mutations \+ hand-labeled real AI-generated diffs) benchmarked head-to-head against a simple deterministic linter \+ diff-size baseline.

# **5\. Research Foundations Adopted**

* **Tao et al. (NeurIPS 2025 — CGM):** 6-node / 4-edge AST \+ symbol-resolved code graph, cycle-safe traversal on reference edges, and incremental graph delta updates.  
* **Gandhi et al. (arXiv 2025):** Offline BM25 lexical retrieval over commit messages and source code for task-to-file relevance, plus concise Top-K context extraction (`K = 5`).  
* **Göçmen et al. (EMSE 2025 — CHID):** Hybrid call-graph PageRank impact centrality combined with Mining Software Repositories (MSR) metrics (code churn, bug frequency, co-changed files).  
* **Zimmermann et al. (IEEE TSE 2005 — ROSE):** Historical co-change evolutionary coupling to flag missing companion files before commit, filtering out noisy bulk commits touching `> 30` files.

# **6\. System Boundaries & Explicit v1 Non-Goals**

To guarantee sub-second determinism and near-zero false alarms, ScopeGuard strictly checks what can be proven from source structure and local Git history:

* **No Runtime / Dynamic Penetration Testing (DAST):** ScopeGuard does not run target services, spin up sandboxes, or perform live web fuzzing.  
* **No Whole-Program Dynamic Taint Tracking:** ScopeGuard checks deterministic AST source-to-sink patterns and API route surface hygiene; it does not perform interprocedural symbolic execution.  
* **No Web Application or Cloud Backend:** ScopeGuard is strictly a local CLI \+ packaged `SKILL.md` (with optional static offline `--html` output). Zero servers, zero telemetry uploads, zero LLM API calls inside the engine.  
* **v1 Language Scope:** Python and TypeScript/JavaScript/TSX only. Additional languages are added modularly later by implementing the Unified IR parser interface.  
* **No Unverified Benchmark Claims:** Never hardcode or invent Precision, Recall, FPR, or latency figures in docs or README; report only measured outputs from `benchmarks/results.json`.

# **7\. Product Do's & Don'ts for Contributors and Agents**

* **Do** keep every check deterministic, fast, and explainable from local AST, graph, and Git evidence.  
* **Do** preserve pre-existing developer work and emit clear recovery paths on every rollback.  
* **Do** minimize false alarms on legitimate multi-file edits (matching test-file exemptions, conservative co-change thresholds, graceful degradation when `dynamic_ratio < 0.5`).  
* **Do not** leak raw machine diagnostics, rule codes, emojis, or decorative checkmarks into user-facing prose.  
* **Do not** add external databases, web frameworks, LLM SDKs, or cloud dependencies to the core package.  
* **Do not** silently pass on internal errors — always fail closed with exit code `1`.

