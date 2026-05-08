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

### 1a — Load TodoWrite (mandatory first step)

`TodoWrite` is a deferred tool — its schema is not loaded until explicitly fetched. **Call `ToolSearch` now, before any other work:**

```
ToolSearch: "select:TodoWrite"
```

Do not proceed to 1b until `ToolSearch` returns the schema. This is a blocking requirement — skipping it means the TODO list will not render and the user will see no progress tracking.

### 1b — Bootstrap TODO immediately

As soon as `ToolSearch` returns, call `TodoWrite` with the initial skeleton before doing any other work. Function names are not known yet — use placeholder tasks. The user must see a TODO list from the very first moment:

```
[ ] Phase 1 — Precheck, extract functions, check registry   ← in_progress immediately
[ ] Phase 2 — Validate functions
[ ] Phase 3 — Print readiness report
[ ] Phase 4 — Regenerate dashboard
```

Mark Phase 1 `in_progress` right away. This gives the user visible progress tracking from the start, not after extraction completes.

After extraction + registry check, **update** the TODO list: replace the Phase 2 placeholder with one sub-task per function in the batch.

### 1c — CLI precheck (fail fast)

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

### 1d — Initialize manifest

```bash
mkdir -p /tmp
MANIFEST=/tmp/see_manifest_<source>_<target>_<YYYYMMDD>.json
[ -f "$MANIFEST" ] || echo '{"phase": 1, "functions": {}}' > "$MANIFEST"
```

### 1e — Extract functions

**If `--query` provided:**
```bash
python3 -c "
import sqlglot
from sqlglot.tokens import TokenType

# Build syntax exclusion set from names (avoids AttributeError on missing TokenTypes)
_SYNTAX_NAMES = {
    'SELECT','FROM','WHERE','AND','OR','NOT','IN','ON',
    'GROUP','ORDER','HAVING','LIMIT','CASE','WHEN','THEN',
    'ELSE','END','IS','BETWEEN','LIKE','NULL','TRUE','FALSE',
    'DISTINCT','ALL','ASC','DESC','WITH','JOIN','UNION',
    'INTERSECT','EXCEPT','EXISTS','BY','COMMA','DOT',
    'L_PAREN','R_PAREN','SEMICOLON','STAR','NUMBER','STRING','ALIAS',
}
SYNTAX_TYPES = {getattr(TokenType, n) for n in _SYNTAX_NAMES if hasattr(TokenType, n)}
# SQL expression operators that syntactically look like function calls but are not user functions
EXPR_OPERATORS = {'CAST', 'TRY_CAST', 'CONVERT', 'EXTRACT'}

tokens = sqlglot.Tokenizer(dialect='<source>').tokenize('<query>')
fns = set()
for i, tok in enumerate(tokens):
    if i + 1 < len(tokens) and tokens[i+1].token_type == TokenType.L_PAREN:
        if tok.token_type not in SYNTAX_TYPES and tok.text.upper() not in EXPR_OPERATORS:
            fns.add(tok.text.upper())
print('\n'.join(sorted(fns)))
"
```
Note: This tokenizer-based approach preserves the **original source-dialect function name** (e.g. `CHARINDEX`, not SQLGlot's internal class name `STRPOSITION`). This is required for correct registry lookup — the registry is keyed by source-dialect name. Type-name false positives (e.g. `CHAR` from `CAST(x AS CHAR(20))`) simply return `unknown` from the registry and are harmlessly skipped. Anonymous functions (no dedicated SQLGlot class) are captured naturally since they tokenize as `VAR`.

**If `--function` provided:** function list = `[FUNCTION_NAME]`.

**Check registry for each function:**
```bash
python3 semantic_engine/tools/registry.py read <source> <target> <FUNCTION>
```

- `last_run` within 7 days AND `--refresh` not set → **CACHED HIT**: print verdict immediately, skip agent run (applies to **all** statuses — `semantically-equivalent`, `partially-equivalent`, `not-equivalent`, and `unknown`)
- `last_run` older than 7 days OR `--refresh` set → add to batch for Phase 2
- Exception: `semantic_status = unknown` where **all** cases were SKIPPED due to a stand-in limitation (i.e. `skipped_cases` is non-empty and `counter_examples` is empty and `execution_host` contains `stand-in`) → also treat as cached; re-running against the same stand-in will produce the identical outcome

**Display plan and TODO list:**

Print the plan summary first, then immediately display a human-readable TODO list using `TodoWrite` so the user can track progress in real time:

```
Semantic Equivalence Engine: <source> → <target>
Query    : <query>
Functions: DATEADD, CONVERT_TIMEZONE, TRUNC
Registry : DATEADD (unknown), CONVERT_TIMEZONE (semantically-equivalent ✓ — skipping), TRUNC (unknown)
Running engine for: DATEADD, TRUNC
```

Then call `TodoWrite` with one task per phase and one sub-task per function being validated. Use this structure:

```
[ ] Phase 1 — Extract & registry check          ← mark done before Phase 2 starts
[ ] Phase 2 — Validate functions
    [ ] Validate DATEADD                         ← one task per function in batch
    [ ] Validate TRUNC
[ ] Phase 3 — Print readiness report
[ ] Phase 4 — Regenerate dashboard
```

Mark each task **completed** (`status: "completed"`) as soon as it finishes — do not batch updates. Mark individual function tasks done as each agent returns, not after the whole wave. This gives the human a live view of which functions are resolved and which are still in flight.

Cached registry hits (skipped functions) should be marked completed immediately in Phase 1 with a note like `CONVERT_TIMEZONE — registry cache hit`.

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

**CRITICAL — the prompt must be the verbatim content of `function-agent.md`, not a custom or abbreviated prompt.** Read the file first (`Read semantic_engine/agents/function-agent.md`), then paste its full content with the inputs block prepended. Custom prompts cause agents to skip Step 5a (skipped_cases), omit required verdict fields (execution_host, skipped_cases), and use non-standard counter-example field names — all of which the registry write tool will now reject.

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
2. Collect verdict: `{function, semantic_status, implementation_pending, execution_host, counter_examples, skipped_cases}`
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

## Phase 4 — Regenerate Coverage Dashboard

After printing the readiness report, always regenerate the dashboard and serve it over HTTP so the link is clickable in Chrome:

```bash
python3 semantic_engine/tools/generate_dashboard.py
```

Then start (or restart) a local HTTP server on port 8765 serving the `semantic_engine/` directory:

```bash
pkill -f "python3 -m http.server 8765" 2>/dev/null
python3 -m http.server 8765 --directory semantic_engine/ &>/tmp/dashboard_server.log &
sleep 1
# Verify it's up
curl -s -o /dev/null -w "%{http_code}" http://localhost:8765/dashboard.html
```

Then append to the summary output:

```
Dashboard → http://localhost:8765/dashboard.html
```

If the generate script errors, print a warning but **do not fail the run**. If the HTTP server fails to start, fall back to printing the file path `semantic_engine/dashboard.html` with a note that the server could not start. The dashboard is a convenience artifact, not a hard output.

---

## Important

- **Always spawn agents with `model: "sonnet"`** — never use the default. Function-agents are not reasoning-heavy enough to justify Opus latency or cost.
- Registry is always checked before any DB calls — cached results are free
- `exp.Anonymous` functions are **not skipped** — they are the primary gap-discovery target
- Function agents run in waves of 5 parallel — wall time ≈ `ceil(N/5) × slowest agent`
- Bash calls in agents must set `timeout: 60000` (60s) — prevents hangs on auth prompts or slow networks
- Manifest written after every phase — crash at any point is recoverable
- Never hardcode dialect behavior — all docs URLs and CLI commands are in `semantic_engine/context/dialects.md`
