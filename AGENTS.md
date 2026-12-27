# ScopeGuard — Team Agent Instructions

## Before Starting Any Task
Read these project docs first (source of truth for rules, CI bans, architecture, and workflow):
- `.docs/engineering_rules.md`
- `.docs/architecture.md`
- `.docs/context.md`

## Ownership & Boundaries
- Follow assigned folder and test ownership defined in `.github/CODEOWNERS`.
- Do not edit files outside your assigned ownership or modify frozen `src/scopeguard/ir/` contracts without coordinating with the owner / Tech Lead.

## Execution Protocol & Scope Lock
- **Current-Task-Only Scope Lock:** Work strictly on the single task described in the active prompt. Do not jump ahead to future tasks/phases or refactor unrelated files.
- **Plan -> Confirm -> Implement -> Verify:** Explain which files will be created or modified, what each change does, and how it will be tested, then wait for explicit developer confirmation before creating or editing files.
- **Verification:** Run the relevant `pytest` tests plus `tests/test_guardrails.py` and report actual observed results only.
- **Pre-Push Summary:** Before any `git push`, present the Pre-Push & "Can We Call It a Day?" Summary defined in `.docs/engineering_rules.md`.
- **Human Approval Gate:** Never run `git push` without explicit developer approval.
