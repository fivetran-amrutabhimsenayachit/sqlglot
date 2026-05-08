---
name: semantic-engine
description: Semantic Equivalence Engine — validates semantic equivalence of SQL function transpilation between dialect pairs. Extracts functions from a query, fetches real dialect docs, generates adversarial test cases, executes on both databases, compares results, and writes a verdict to the registry. Registry hits are returned instantly; unknowns trigger a live engine run.
---

# Semantic Equivalence Engine

## Context Loaded Per Phase

| Phase | Files loaded |
|-------|-------------|
| 1 — Extract | none (SQLGlot AST only) |
| 2 — Validate | `semantic_engine/agents/function-agent.md` × N (spawned in parallel — each agent owns its own doc fetch + DB execution) |
| 3 — Report | none (reads registry directly) |

`semantic_engine/context/` files are never loaded by the orchestrator — only by agents that need them.

---

## Usage

| Mode | Command | Behavior |
|------|---------|----------|
| Query validation | `/semantic-engine --query "SELECT DATEADD('month', 1, d) FROM t" --from snowflake --to duckdb` | Validates all functions in the query |
| Single function | `/semantic-engine --function DATEADD --from snowflake --to duckdb` | Validates one named function |
| Force refresh | `/semantic-engine --refresh --query "..."` | Re-runs even for recently validated (semantically-equivalent) functions |

---

## Phase 1 — Precheck, Extract Functions, Check Registry

### 1a — CLI precheck (fail fast)

Before any agent work, verify both CLIs are installed and authenticated. Run in parallel:

```bash
# Source CLI check (example: snowflake)
snow --version 2>&1 | head -1
```

```bash
# Dest CLI check (example: duckdb)
duckdb --version 2>&1 | head -1
```

If either errors with "command not found" or auth fails: **abort the run** with a single clear error message naming the missing CLI. Do not spawn any agents.

### 1b — Initialize manifest

```bash
mkdir -p /tmp
MANIFEST=/tmp/see_manifest_<source>_<target>_<YYYYMMDD>.json
[ -f "$MANIFEST" ] || echo '{"phase": 1, "functions": {}}' > "$MANIFEST"
```

### 1c — Extract functions

**If `--query` provided:**
```bash
python3 -c "
import sqlglot, sqlglot.expressions as exp
tree = sqlglot.parse_one('<query>', read='<source>')
fns = {type(n).__name__ if not isinstance(n, exp.Anonymous) else n.name.upper()
       for n in tree.find_all(exp.Func)}
print('\n'.join(sorted(fns)))
"
```
Note: `exp.Anonymous` nodes signal functions SQLGlot has no dedicated class for — these are **primary targets**, not skipped.

**If `--function` provided:** function list = `[FUNCTION_NAME]`.

**Check registry for each function:**
```bash
python3 semantic_engine/tools/registry.py read <source> <target> <FUNCTION>
```

- `semantic_status = semantically-equivalent` AND `last_run` within 7 days AND `--refresh` not set → **CACHED HIT**: print verdict immediately, skip agent run
- Anything else → add to batch for Phase 2

**Display plan:**
```
Semantic Equivalence Engine: <source> → <target>
Query    : <query>
Functions: DATEADD, CONVERT_TIMEZONE, TRUNC
Registry : DATEADD (unknown), CONVERT_TIMEZONE (semantically-equivalent ✓ — skipping), TRUNC (unknown)
Running engine for: DATEADD, TRUNC
```

Capture sqlglot version once for the batch:
```bash
python3 -c "import sqlglot; print(sqlglot.__version__)"
```

---

## Phase 2 — Validate Functions (parallel, capped fan-out)

**If N ≤ 2**: run function-agent steps sequentially in the current context.

**If N > 2**: spawn function-agents using the **Agent tool** with these exact parameters:

```
subagent_type: "general-purpose"
model:         "sonnet"             ← required, do not omit; uses Sonnet for cost + speed
description:   "Validate <FUNCTION>"
prompt:        <full content of semantic_engine/agents/function-agent.md, with the inputs block at the top filled in>
```

**Concurrency cap: 5 parallel agents per message.** If N > 5, spawn in waves:
- Wave 1: agents 1–5 in a single message (parallel)
- Wait for all 5 to return
- Update manifest, then Wave 2: agents 6–10
- Repeat until done

This prevents doc-site rate limiting, Anthropic API limits, and database connection saturation. Wall time = `ceil(N/5) × slowest_agent`.

Each agent owns its full pipeline: parallel doc fetch (source + dest) → coverage table → transpile → parallel DB execution (source + dest) → compare → explain → write registry.

Inputs block to embed at the top of each agent prompt:
```
function:        "DATEADD"
source_dialect:  "snowflake"
dest_dialect:    "duckdb"
sqlglot_version: "<version>"
```

On each agent returning:
1. Update `/tmp/see_manifest_<source>_<target>_<YYYYMMDD>.json` immediately (crash safety)
2. Collect verdict: `{function, semantic_status, implementation_pending, counter_examples}`
3. If an agent returns malformed JSON or no verdict: record `semantic_status: unknown`, `note: "agent did not return verdict"` and continue — do not block the rest of the run.

---

## Phase 3 — Print Readiness Report

```
Pre-migration readiness: <source> → <target>
══════════════════════════════════════════════

  DATEADD            ⚠  partially-equivalent      (engine run)
    ↳ DATEADD('month', 1, '2024-01-31'::DATE) → source: 2024-02-29, target: 2024-02-28
    ↳ Snowflake snaps to end of month; DuckDB does not. Affects month-end date processing.

  TRUNC              ✅ semantically-equivalent    (engine run)

  CONVERT_TIMEZONE   ✅ semantically-equivalent    (registry cache)

──────────────────────────────────────────────
Summary: 2/3 functions safe to migrate.
1 function has known divergence → implementation_pending: true
```

Status icons: `✅ semantically-equivalent` | `⚠ partially-equivalent` | `✗ not-equivalent` | `❓ unknown`

---

## Important

- **Always spawn agents with `model: "sonnet"`** — never use the default. Function-agents are not reasoning-heavy enough to justify Opus latency or cost.
- Registry is always checked before any DB calls — cached results are free
- `exp.Anonymous` functions are **not skipped** — they are the primary gap-discovery target
- Function agents run in waves of 5 parallel — wall time ≈ `ceil(N/5) × slowest agent`
- Bash calls in agents must set `timeout: 60000` (60s) — prevents hangs on auth prompts or slow networks
- Manifest written after every phase — crash at any point is recoverable
- Never hardcode dialect behavior — all docs URLs and CLI commands are in `semantic_engine/context/dialects.md`
