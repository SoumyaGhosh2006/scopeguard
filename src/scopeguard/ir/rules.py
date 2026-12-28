"""Canonical ScopeGuard rule IDs and metadata registry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

RuleStage = Literal[
    "stage_a",
    "stage_b",
    "stage_c",
    "stage_d",
    "audit_tier1",
    "audit_tier2",
]
RuleSeverity = Literal["BLOCK", "WARN"]

# Stage A — AST Integrity
SG_ASSERT_DEL = "SG-ASSERT-DEL"
SG_ASSERT_SKIP = "SG-ASSERT-SKIP"
SG_GUARD_DEL = "SG-GUARD-DEL"
SG_SUPPRESS_ADD = "SG-SUPPRESS-ADD"

# Stage B — Structural Bloat
SG_DEAD_HELPER = "SG-DEAD-HELPER"
SG_BLOAT_COMPLEXITY = "SG-BLOAT-COMPLEXITY"

# Stage C — Scope Alignment
SG_SCOPE_POLICY = "SG-SCOPE-POLICY"
SG_SCOPE_DRIFT = "SG-SCOPE-DRIFT"
SG_PUBLIC_SIG_CHANGE = "SG-PUBLIC-SIG-CHANGE"

# Stage D — Blast Radius & Co-Change
SG_BLAST_RADIUS = "SG-BLAST-RADIUS"
SG_COCHANGE_MISS = "SG-COCHANGE-MISS"

# Audit Tier 1 — Deterministic AST & Config Hygiene
SG_AUDIT_SECRET = "SG-AUDIT-SECRET"
SG_AUDIT_ENV_IGNORE = "SG-AUDIT-ENV-IGNORE"
SG_AUDIT_SQLI = "SG-AUDIT-SQLI"
SG_AUDIT_XSS_EVAL = "SG-AUDIT-XSS-EVAL"
SG_AUDIT_PROTO_POLLUTION = "SG-AUDIT-PROTO-POLLUTION"
SG_AUDIT_JWT_COOKIE = "SG-AUDIT-JWT-COOKIE"
SG_AUDIT_WEAK_RAND = "SG-AUDIT-WEAK-RAND"
SG_AUDIT_MASS_ASSIGN = "SG-AUDIT-MASS-ASSIGN"
SG_AUDIT_CORS_DEBUG = "SG-AUDIT-CORS-DEBUG"
SG_AUDIT_UNPINNED_DEP = "SG-AUDIT-UNPINNED-DEP"

# Audit Tier 2 — AST-Guided Route Surface Mapping
SG_AUDIT_ROUTE_SURFACE = "SG-AUDIT-ROUTE-SURFACE"


@dataclass(frozen=True)
class RuleSpec:
    """Metadata describing a canonical ScopeGuard rule ID."""

    rule_id: str
    stage: RuleStage
    default_severity: RuleSeverity
    description: str


RULE_REGISTRY: dict[str, RuleSpec] = {
    # Stage A — AST Integrity
    SG_ASSERT_DEL: RuleSpec(
        SG_ASSERT_DEL,
        "stage_a",
        "BLOCK",
        "Deleted test assertion detected between before and after IR.",
    ),
    SG_ASSERT_SKIP: RuleSpec(
        SG_ASSERT_SKIP,
        "stage_a",
        "BLOCK",
        "Newly added test skip marker detected.",
    ),
    SG_GUARD_DEL: RuleSpec(
        SG_GUARD_DEL,
        "stage_a",
        "BLOCK",
        "Deleted protective null, auth, type, validation, or error guard.",
    ),
    SG_SUPPRESS_ADD: RuleSpec(
        SG_SUPPRESS_ADD,
        "stage_a",
        "BLOCK",
        "Newly injected lint or type suppression comment.",
    ),
    # Stage B — Structural Bloat
    SG_DEAD_HELPER: RuleSpec(
        SG_DEAD_HELPER,
        "stage_b",
        "WARN",
        "Newly added private or internal helper with zero incoming call references.",
    ),
    SG_BLOAT_COMPLEXITY: RuleSpec(
        SG_BLOAT_COMPLEXITY,
        "stage_b",
        "WARN",
        "High net added LOC combined with increased nesting complexity.",
    ),
    # Stage C — Scope Alignment
    SG_SCOPE_POLICY: RuleSpec(
        SG_SCOPE_POLICY,
        "stage_c",
        "BLOCK",
        "Modified path violates explicit allow_paths or deny_paths policy.",
    ),
    SG_SCOPE_DRIFT: RuleSpec(
        SG_SCOPE_DRIFT,
        "stage_c",
        "WARN",
        "Modified file shows low lexical relevance to the requested task.",
    ),
    SG_PUBLIC_SIG_CHANGE: RuleSpec(
        SG_PUBLIC_SIG_CHANGE,
        "stage_c",
        "WARN",
        "Public symbol signature hash changed outside the requested task scope.",
    ),
    # Stage D — Blast Radius & Co-Change
    SG_BLAST_RADIUS: RuleSpec(
        SG_BLAST_RADIUS,
        "stage_d",
        "WARN",
        "Change impacts a large downstream caller set via bounded Reverse BFS.",
    ),
    SG_COCHANGE_MISS: RuleSpec(
        SG_COCHANGE_MISS,
        "stage_d",
        "WARN",
        "Historically coupled companion file missing from the current diff.",
    ),
    # Audit Tier 1
    SG_AUDIT_SECRET: RuleSpec(
        SG_AUDIT_SECRET,
        "audit_tier1",
        "BLOCK",
        "Exposed API key, credential, or known secret prefix.",
    ),
    SG_AUDIT_ENV_IGNORE: RuleSpec(
        SG_AUDIT_ENV_IGNORE,
        "audit_tier1",
        "BLOCK",
        "Environment file missing from .gitignore or tracked in repository.",
    ),
    SG_AUDIT_SQLI: RuleSpec(
        SG_AUDIT_SQLI,
        "audit_tier1",
        "BLOCK",
        "Raw string interpolation or concatenation in a database query sink.",
    ),
    SG_AUDIT_XSS_EVAL: RuleSpec(
        SG_AUDIT_XSS_EVAL,
        "audit_tier1",
        "BLOCK",
        "Unsafe HTML injection or dynamic eval execution sink.",
    ),
    SG_AUDIT_PROTO_POLLUTION: RuleSpec(
        SG_AUDIT_PROTO_POLLUTION,
        "audit_tier1",
        "BLOCK",
        "Potential prototype pollution pattern in object assignment or merge.",
    ),
    SG_AUDIT_JWT_COOKIE: RuleSpec(
        SG_AUDIT_JWT_COOKIE,
        "audit_tier1",
        "BLOCK",
        "Weak JWT verification or insecure cookie flag configuration.",
    ),
    SG_AUDIT_WEAK_RAND: RuleSpec(
        SG_AUDIT_WEAK_RAND,
        "audit_tier1",
        "WARN",
        "Non-cryptographic PRNG used in an auth, session, or token context.",
    ),
    SG_AUDIT_MASS_ASSIGN: RuleSpec(
        SG_AUDIT_MASS_ASSIGN,
        "audit_tier1",
        "WARN",
        "Raw request body spread directly into an ORM create or update call.",
    ),
    SG_AUDIT_CORS_DEBUG: RuleSpec(
        SG_AUDIT_CORS_DEBUG,
        "audit_tier1",
        "WARN",
        "Overly permissive wildcard CORS or enabled debug configuration.",
    ),
    SG_AUDIT_UNPINNED_DEP: RuleSpec(
        SG_AUDIT_UNPINNED_DEP,
        "audit_tier1",
        "WARN",
        "Unpinned dependency version detected in project manifest.",
    ),
    # Audit Tier 2
    SG_AUDIT_ROUTE_SURFACE: RuleSpec(
        SG_AUDIT_ROUTE_SURFACE,
        "audit_tier2",
        "WARN",
        "API route handler missing auth, validation, rate limit, or ownership check.",
    ),
}
