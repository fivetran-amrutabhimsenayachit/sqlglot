# Cross-Dialect Semantic Equivalence Engine

## About This Document

End-to-end implementation plan for the Semantic Equivalence Engine. Reflects the **as-built** implementation, not the original hackathon design. Anything aspirational is called out in the *Future Work* section at the bottom.

Key things to note:

- **Built as a Claude Code skill** — the orchestrator lives at `.claude/skills/semantic-engine/SKILL.md` and is invoked via `/semantic-engine`. Logic lives in agent system prompts; Python is thin wiring (registry, normalization).
- **Per-function, doc-grounded test generation** — for each function in a query, a function-agent reads official source + destination docs in parallel, builds an explicit argument coverage table, and generates adversarial test cases targeting documented divergence points.
- **Two DB hits per function** — every test case for a function is packed into a single SELECT with aliased columns. One query runs on the source, one on the target. Results are compared by alias name after normalization.
- **Capped parallelism** — function-agents run in waves of up to 5 in parallel. Wall time ≈ `ceil(N/5) × slowest agent`. Prevents doc-site rate limiting, Anthropic API limits, and DB connection saturation.
- **Automatic gap discovery** — `exp.Anonymous` functions (those SQLGlot has no dedicated class for) are not skipped. They are the primary target. The engine attempts execution on both sides and lets the result determine the verdict.
- **Registry as work queue** — every engine run writes to `semantic_registry/{source}_to_{target}.json`. Functions with `partially-equivalent` or `not-equivalent` verdicts are flagged `implementation_pending: true`, creating a prioritized backlog for SQLGlot engineers.
- **Dialect-agnostic by design** — adding a dialect = one row in `context/dialects.md`. No code changes; agents read the config dynamically.

---

## Problem Statement

When migrating queries across data warehouses (Snowflake → DuckDB → BigQuery → PostgreSQL), engineers have no way to know — **before attempting the migration** — whether their query will transpile correctly. They find out by trying and failing.

SQLGlot's Snowflake → DuckDB path is the most mature — ~90% of functions have been implemented and validated by the Tobiko team. The engine targets the larger unsolved problem: dialect pairs like Redshift → DuckDB and Databricks → DuckDB, where transpilation has not been systematically verified and engineers migrating from these sources have no readiness signal at all. SQLGlot supports 31+ dialects; for most dialect pairs the validated function count is close to zero.

The root causes:

1. **No pre-migration readiness signal** — there is no registry of which functions SQLGlot handles correctly for a given dialect pair. Engineers cannot ask "will this query work?" before committing to a migration path.

2. **Unimplemented functions fail silently** — functions not yet implemented in SQLGlot fall through to `exp.Anonymous`, a catch-all with no warning. The transpiled SQL either errors on the target database (caught only at runtime) or runs but produces wrong results on edge-case inputs (never caught, silently wrong in production). Engineers have no way to distinguish "implemented and validated" from "passed through and hoped for the best."

Current approaches fail to address this:
- **Manual testing** — time-consuming, samples ~10% of functions, misses edge cases
- **AST comparison** — different syntax can be semantically equivalent; same syntax can behave differently
- **Static analysis** — cannot verify runtime behavior across different engines
- **Reading documentation** — describes intended behavior, not actual edge-case behavior on real databases

---

## Solution

A registry-first pre-migration readiness check, backed by an AI-powered validation engine.

**For migration engineers:** Before migrating a query, scan it through the engine. Every function in the query is looked up in the registry. If it is there with a fresh `semantically-equivalent` verdict, the answer is returned instantly — no DB calls, no agent run. If it is not in the registry (or is stale, or has a non-equivalent verdict), the engine runs, validates the function against live databases, and stores the result. The engineer gets a per-function readiness report before writing a single line of migrated SQL.

**For SQLGlot developers:** The registry is a live map of what is implemented, what is validated, and what is pending. The `implementation_pending` flag on each entry is an auto-generated work queue — no manual triage needed.

The engine uses Claude to:

1. **Generate adversarial test data** by reading official dialect docs and reasoning about known divergence patterns
2. **Execute** the source function and its transpiled equivalent on their respective databases
3. **Compare results** and identify counter-examples (by alias name, after normalization)
4. **Explain differences** in natural language and write the verdict to the registry

---

## How It Works

### Folder Layout (as-built)

The engine is a **Claude Code skill**, not a standalone Python program. The orchestration logic lives in the skill's `SKILL.md`. Python is thin wiring (registry I/O, result normalization).

```
sqlglot/                                  # repo root
  .claude/skills/semantic-engine/
    SKILL.md                              # orchestrator — Claude reads this when /semantic-engine is invoked
  semantic_engine/                        # module — agent definitions and tools
    CLAUDE.md                             # codebase rules + tool contracts (loaded when working in this module)
    README.md                             # human guide — how to run, add a dialect, interpret output
    agents/
      function-agent.md                   # sub-agent: owns the full pipeline for ONE function
    context/
      dialects.md                         # docs URLs + CLI commands per dialect — source of truth
    tools/
      compare_results.py                  # CLI: normalize + compare source vs target result dicts
      registry.py                         # CLI: read/write semantic_registry/*.json
      test_compare_results.py             # unit tests for normalization
    plan/
      PLAN.md                             # this document
  semantic_registry/                      # versioned verdict store
    snowflake_to_duckdb.json              # one file per dialect pair, keyed by function name (UPPERCASE)
```

What is intentionally **not** here:
- No `main.py` / Python CLI entry point — the skill is the entry point.
- No `orchestrator.md` agent — the orchestrator is the skill (`SKILL.md`).
- No `explainer.md` agent — explanation is Step 7 inside `function-agent.md`, written by the same agent that ran the comparison.
- No separate `execute_sql.py` / `fetch_docs.py` / `transpile.py` tools — agents call `snow`, `duckdb`, `WebFetch`, and `sqlglot.transpile` directly.
- No PyArrow comparison — `tools/compare_results.py` uses Python normalization (`decimal.Decimal`, ISO 8601 strings, NULL ≡ NULL).

The `semantic_registry/` directory sits at the repo root — versioned with the code so registry updates ship in the same PR as transpilation fixes.

---

### Agent Structure (as-built)

Two-tier, not three-tier. There is no separate orchestrator agent and no separate explainer agent.

```
Skill (SKILL.md)                              ← orchestrator: extract, check registry, fan out, report
└── Function Agents (model: sonnet, ≤5 in parallel per wave)
    ├── Function Agent: TO_CHAR              ─┐
    │   ├── Step 1: parallel docs fetch       │
    │   │           (source + dest)           │
    │   ├── Step 2: extract args + edge cases │  N agents in parallel,
    │   ├── Step 3: build coverage table      │  capped at 5 per wave.
    │   │           → /tmp/see_coverage_*.txt │  Wall time ≈
    │   ├── Step 4: transpile via sqlglot     │  ceil(N/5) × slowest.
    │   │           → /tmp/see_dest_*.sql     │
    │   ├── Step 5: parallel DB execution     │
    │   │           (snow + duckdb)           │
    │   ├── Step 6: compare results           │
    │   ├── Step 7: explain counter-examples  │
    │   ├── Step 8: write registry            │
    │   └── Step 9: return JSON verdict      ─┘
    ├── Function Agent: COUNT
    └── Function Agent: GET_IGNORE_CASE
```

**Model rule**: every Function Agent is spawned with `subagent_type: "general-purpose"`, `model: "sonnet"`. Function-agents are tool-orchestration heavy, not reasoning-heavy — Sonnet handles the workload at lower cost and faster wall time than Opus.

**Concurrency cap**: 5 parallel agents per message. For N > 5 functions, the orchestrator spawns in waves of 5, waits for the wave to return, updates the manifest, then spawns the next wave.

---

### End-to-End Flow

#### Phase 1 — Precheck, Extract, Check Registry (orchestrator)

1. **CLI precheck (parallel)** — `snow --version` and `duckdb --version`. If either fails, abort before spawning any agents.
2. **Manifest init** — `/tmp/see_manifest_<source>_<target>_<YYYYMMDD>.json` is created (or kept) for crash-safe progress tracking.
3. **Function extraction** — `sqlglot.parse_one(query, read=source).find_all(exp.Func)` gives every function node, including nested ones and `exp.Anonymous` instances (the latter use the literal function name, not the class name).
4. **Registry lookup** — `python3 semantic_engine/tools/registry.py read <source> <target> <FUNCTION>` for each. A function with `semantic_status = semantically-equivalent` and `last_run` within 7 days is a **cached hit** — its verdict is printed instantly and it is not added to the agent batch (unless `--refresh` is set).

The orchestrator captures the sqlglot version once for the batch and embeds it into every agent prompt.

#### Phase 2 — Validate (function-agents in parallel waves of 5)

Each function-agent owns its full pipeline. The 9 steps below run **inside one agent context, per function**:

1. **Fetch source + dest docs in parallel** — single message, two `WebFetch` calls. URLs come from `context/dialects.md` (per-function URL pattern when one exists, else category page). If both URLs 404, return early with `unknown` + `note: "docs not found"`.
2. **Extract function info** — signature, args, return type, NULL behavior, edge cases, variants. Mandatory: any cross-dialect divergence noted in either page is added to `edge_cases` as a concrete test scenario.
3. **Build argument coverage table** — explicit table written to `/tmp/see_coverage_{FUNCTION}.txt` covering: every documented arg type/value, NULL per arg position, optional-arg both modes, string short/long/empty/pattern, integer zero/negative/float, array empty/single/with-NULL, type-selector within and exceeding constraint, semantic discriminator (one literal, one column reference), every cross-dialect divergence from Step 2, optional-clause modifiers (FILTER, WITHIN GROUP, IGNORE NULLS, ORDER BY-in-aggregate, window PARTITION BY/FRAME), wildcard variants if documented, plus date/time-specific rules (all units, week semantics, negative interval, float increment, overflow, DATE vs TIMESTAMP, timezone, format string, parameter ordering). Step 3b is a **gate** — every row marked ✓/N/A/✗ before any SQL is written.
4. **Transpile** — assemble one source SELECT with every aliased column, write to `/tmp/see_src_query_{FUNCTION}.sql`, transpile via `sqlglot.transpile(read=source, write=dest)`, write transpiled SQL to `/tmp/see_dest_query_{FUNCTION}.sql`. Reading SQL from a file (instead of inlining via `-q "..."`) avoids shell quoting breakage when the SQL contains `'literal'`.
5. **Run source + dest in parallel** — single message, two Bash calls (`snow sql -f file.sql` + `duckdb -json < file.sql`), each with `timeout: 60000`. Errors are handled per-side, per-alias: source errors mark individual aliases SKIPPED; dest catalog/syntax errors mark all aliases `not-equivalent`; per-alias dest errors mark only those aliases `not-equivalent`. Never abort the batch on partial errors.
6. **Compare** — `python3 semantic_engine/tools/compare_results.py --source-results '<json>' --target-results '<json>'`. Comparison is **by alias name**, not position. Normalization: dates/timestamps → ISO 8601 string, numerics → `Decimal`, strings → trailing-whitespace stripped, NULL on both sides = MATCH.
7. **Explain** — for each counter-example, 2–3 sentences citing the specific Step-2 `edge_cases` entry that explains the divergence and noting whether real workloads are affected.
8. **Write registry** — `python3 semantic_engine/tools/registry.py write <source> <target> <FUNCTION> '<verdict_json>'`.
9. **Return** — JSON verdict block only (no SQL, no raw results).

Status determination at Step 6:
- 100% match, no SKIPPED/FAILED → `semantically-equivalent`, `implementation_pending: false`
- Some aliases match, some diverge → `partially-equivalent`, `implementation_pending: true`
- All aliases marked `not-equivalent` (entire query fails on dest, or every alias errors) → `not-equivalent`, `implementation_pending: true`
- Docs not found, CLI timeout, or agent returned no verdict → `unknown` (not actionable; re-run later)

The orchestrator updates the manifest after every agent returns. If an agent returns malformed JSON or no verdict, the orchestrator records `unknown` for that function and continues — the rest of the batch is not blocked.

#### Phase 3 — Print Readiness Report (orchestrator)

The orchestrator reads the registry directly and prints a per-function readiness summary with counter-examples for non-equivalent verdicts, marking each row as either `(engine run)` or `(registry cache)`.

```
Pre-migration readiness: snowflake → duckdb
══════════════════════════════════════════════════════════════════════════

  COUNT              ✅ semantically-equivalent  (engine run)
  TO_CHAR            ⚠  partially-equivalent     (engine run)
    ↳ TO_CHAR(12345.67, '$999,999.00') → "  $12,345.67" vs "12345.67"
    ↳ SQLGlot drops the numeric format string; DuckDB has no equivalent format model.
  GET_IGNORE_CASE    ✗  not-equivalent           (engine run)
    ↳ Catalog Error: get_ignore_case does not exist in DuckDB.
    ↳ No expression class in SQLGlot — emitted verbatim. Needs a JSON-path lowering.

──────────────────────────────────────────────────────────────────────────
Summary: 1/3 safe to migrate. 2 functions implementation_pending: true.
```

Status icons: `✅ semantically-equivalent` | `⚠ partially-equivalent` | `✗ not-equivalent` | `❓ unknown`

---

### Anonymous Function Flow (gap discovery)

When a function resolves to `exp.Anonymous`, the function-agent does **not** skip it. It is the primary target of this engine.

1. Agent generates adversarial cases as for any other function.
2. Agent runs source SQL on source DB — records results.
3. Agent attempts transpilation via SQLGlot. If the output still contains an `Anonymous` node for the target dialect, that is recorded as a **gap** (no expression class in SQLGlot for this function in this dialect pair).
4. Agent runs the transpiled SQL on the target DB:
   - Catalog/syntax error → `not-equivalent`, `implementation_pending: true`
   - Runs and matches → `semantically-equivalent` (rare for genuine `Anonymous`, but possible if the function name happens to exist on both sides with identical semantics)
   - Runs and diverges → `partially-equivalent` with counter-examples

This is how the engine **automatically discovers** transpilation gaps without prior knowledge of which functions are covered. Engineers don't need to know in advance — the engine surfaces the gaps.

---

### Adversarial Data Generation

Test cases must always be valid SQL on the source side — a case that errors on the source produces a meaningless comparison. The function-agent uses a two-phase approach: **propose, then validate**.

#### Phase 1: Doc-grounded reasoning

Before generating any cases, the agent reads the official function documentation for both dialects (URLs come from `context/dialects.md`). From the docs the agent extracts:
- Accepted argument types and valid ranges
- Return type and format
- Explicitly documented edge case behavior (NULL handling, empty input, overflow, etc.)
- Cross-dialect divergences (mandatory — every divergence becomes a test scenario)

This grounds every proposed case in documented behavior, not guesses. **Names like `TRUNC`, `POSITION`, `TRIM` can span multiple categories — the agent never infers semantics from the name alone.**

#### Phase 2: Coverage table (Step 3 of the agent)

The agent fills out an explicit coverage table before writing any SQL. Coverage rules cover NULL-per-arg-position, optional-arg both-modes, string short/long/empty/pattern, integer zero/negative/float, array empty/single/with-NULL, type-selector within and exceeding constraint, semantic discriminator (literal AND column reference), every cross-dialect divergence from Step 2, optional-clause modifiers, wildcard variants. Date/time functions add: all documented units, week semantics, negative interval, float increment, overflow, DATE-vs-TIMESTAMP, timezone, format string, parameter ordering.

The table is written to `/tmp/see_coverage_{FUNCTION}.txt` and a "Pre-SQL Coverage Gate" checklist is appended marking each rule ✓ / N/A / ✗ BLOCKED. Step 4 (transpile) is gated on this table being complete.

#### Phase 3: Validation against real databases (correctness gate)

All test cases for a function are packed into a single SELECT (one column per case, with descriptive aliases). This means **two DB hits total per function** — one on source, one on target.

The source query runs once on the source database. The agent reads the full CLI output — both results and any error messages — and maps them back to aliases:
- Cases that **error** → identified by alias in the error message, marked `SKIPPED`, do not abort the batch
- Cases that **return a value** → result recorded per alias as expected source output

The transpiled query runs once on the target database, same approach:
- If the **entire query fails** (e.g. Catalog Error — function does not exist) → all cases marked `not-equivalent`
- Cases that **error individually** → marked `not-equivalent` per alias
- Cases that **return a value** → compared against source output per alias

The agent never aborts on a partial failure — it notes the outcome per alias and continues.

Execution commands (read from `context/dialects.md`):
- Snowflake: `snow sql -f /tmp/see_src_query_{FUNCTION}.sql --format json`
- DuckDB: `duckdb -json < /tmp/see_dest_query_{FUNCTION}.sql`

Inline SQL (`-q "..."`) is **never** used — embedded single quotes (`'2024-01-31'::DATE`) break shell quoting.

#### Phase 4: Counter-example identification

Any alias where both sides execute but produce different normalized values is a counter-example. The agent then:
- Confirms it is a true divergence (not floating-point noise, not a timezone display artifact — `compare_results.py`'s normalization handles common false positives)
- Cites the specific Step-2 `edge_cases` entry that explains the difference
- Generates a 2–3 sentence natural language explanation (Step 7)

---

### Result Comparison

The focus is **semantic value equivalence only** — whether both queries return the same data, regardless of how the type is represented. Type labels (`DATE` vs `TIMESTAMP`, `VARCHAR` vs `TEXT`, `INTEGER` vs `BIGINT`) are irrelevant.

`tools/compare_results.py` normalizes every value before comparing:
- Dates and timestamps → ISO 8601 string (TIMESTAMP at midnight with zero fractional seconds collapses to DATE; trailing-zero microseconds are stripped: `.000` → ``, `.120` → `.12`)
- Numerics → `decimal.Decimal` normalized (avoids float precision noise; `1.50` ≡ `1.5`)
- Strings → trailing whitespace stripped
- NULLs → both sides NULL = MATCH; one side NULL = counter-example
- Timestamps with explicit offset → handled in the regex but not yet UTC-normalized across timezones (current limitation, see Future Work)

Comparison is **by column alias name**, not by position. This ensures that if SQLGlot reorders or renames columns during transpilation, the comparison still maps correctly.

```
Counter-example found:
  Alias:   end_month_1
  Input:   DATEADD('month', 1, '2024-01-31'::DATE)
  Source:  2024-02-29   (Snowflake: end-of-month preserved)
  Target:  2024-02-28   (DuckDB: no end-of-month snapping)
```

### Natural Language Explanation

Inside the function-agent (Step 7). Each counter-example gets 2–3 sentences:

> "DATEADD with `unit='month'` and a month-end input produces different results because Snowflake snaps to the last day of the target month while DuckDB does not. This affects month-end and quarter-end date processing in any workload that adds intervals to dates derived from a date_trunc or last-day-of-month query."

---

## Risk Signal Surface

### CLI: on-demand verification (as-built)

The engine is a Claude Code skill, invoked from inside Claude Code:

```
/semantic-engine --query "SELECT DATEADD('month', n, d) FROM t" --from snowflake --to duckdb
/semantic-engine --function DATEADD --from snowflake --to duckdb
/semantic-engine --refresh --query "..."
```

Output goes to the Claude Code session — see Phase 3 readiness report above.

### Inline warning during transpilation (future)

Not implemented. Possible future addition: an opt-in `semantic_check=True` argument on `sqlglot.transpile()` that emits a `UserWarning` for any function whose registry status is `partially-equivalent` or `not-equivalent`.

### Coverage dashboard (future)

Static HTML report generated from the registry, by dialect pair:

```
Function        | SF→DuckDB                   | SF→BQ            | SF→Spark
----------------|-----------------------------|------------------|------------------
DATEADD         | ✅ semantically-equivalent  | ❓ unknown       | ❓ unknown
TO_CHAR         | ⚠️  partially-equivalent    | ❓ unknown       | ❓ unknown
COUNT           | ✅ semantically-equivalent  | ✅ s-e           | ⚠️  partial
GET_IGNORE_CASE | ✗  not-equivalent           | ❓ unknown       | ❓ unknown
```

---

## Dialect-Agnostic Design

The engine is parameterized by source and target dialect — nothing is hardcoded to Snowflake or DuckDB. All dialect-specific behavior (CLI command + docs URLs by category) is looked up from `context/dialects.md`, which the function-agent reads at the start of every run.

DuckDB docs are organized by category, not per-function. The function-agent classifies the function from the source page and resolves the dest URL from the matching category.

Adding a new dialect = one row in `dialects.md`, plus authentication for its CLI. No code changes — agents read the dialect config dynamically.

---

## Registry: Output of Engine Runs

After the engine runs for a given dialect pair, results are recorded in `semantic_registry/{source}_to_{target}.json`. The registry is the persistent cache of past runs.

### File structure

```
semantic_registry/
  snowflake_to_duckdb.json       # populated
  snowflake_to_bigquery.json     # future
  snowflake_to_spark.json        # future
```

One file per dialect pair keeps the structure flat — 1000+ functions are dict keys in a single file, lookup is O(1), no directory explosion, and adding a new dialect pair = new file with no restructuring.

### Schema

Each file is a dict keyed by function name (UPPERCASE):

```json
{
  "DATEADD": {
    "semantic_status": "semantically-equivalent",
    "implementation_pending": false,
    "last_run": "2026-05-07",
    "counter_examples": [],
    "notes": "21/21 cases match across all units, NULL handling, leap years, month-end snapping..."
  },
  "TO_CHAR": {
    "semantic_status": "partially-equivalent",
    "implementation_pending": true,
    "last_run": "2026-05-07",
    "counter_examples": [
      {
        "alias": "num_currency",
        "input": "TO_CHAR(12345.67, '$999,999.00')",
        "source_result": "  $12,345.67",
        "target_result": "12345.67",
        "explanation": "SQLGlot drops the numeric format string; DuckDB has no SQL format model equivalent."
      }
    ]
  }
}
```

### `semantic_status` values

| Value | Meaning |
|-------|---------|
| `semantically-equivalent` | All test cases match. Safe to migrate. |
| `partially-equivalent` | Some cases match, some diverge. Counter-examples stored. `implementation_pending: true`. |
| `not-equivalent` | Transpiled SQL fails on target (function missing or syntax error). No comparable result for any case. `implementation_pending: true`. |
| `unknown` | No verdict yet — never run, docs not found, or CLI timeout. Re-run needed. |

### `implementation_pending` flag

`true` whenever `semantic_status` is `partially-equivalent` or `not-equivalent`. Counter-examples and explanations are stored alongside. This is the auto-generated work queue: SQLGlot engineers action `implementation_pending: true` entries by fixing the transpilation in `sqlglot/dialects/`, then re-running the engine for that function. The engine overwrites the entry with the new verdict.

### Invariants

- The registry is **never manually edited** — it is always the output of the most recent engine run.
- Every change to a function's transpilation in SQLGlot should trigger a re-run for that function (current trigger is manual; CI integration is future work).
- Cache freshness: a `semantically-equivalent` entry within 7 days is treated as authoritative; `--refresh` forces a re-run.
- Registry is versioned with the SQLGlot code — a transpilation fix and its verdict update ship in the same PR.

### Where the registry lives

In the main `sqlglot` repo at `semantic_registry/`. No external database — the repo is the source of truth.

---

## Registry Use Cases

The registry is a versioned, queryable artifact. Each use case below is either free (registry lookup, no DB calls) or triggers one engine run per unknown/stale function.

1. **Pre-migration readiness check (primary, implemented)** — engineer runs `/semantic-engine --query ...`, every function in the query is looked up in the registry; hits return instantly, unknowns trigger a wave of function-agents.
2. **Project-level migration risk score (future)** — scan a dbt project or folder of SQL files, extract every function, cross-reference the registry, produce a per-project risk score.
3. **Dialect selection advisor (future)** — given a query set, compare registry coverage across multiple target dialects and recommend the dialect with the highest validated coverage for that workload.
4. **Regression detection on PR (future)** — CI step that detects which `sqlglot/dialects/*` files changed and re-runs the engine for affected functions; a previously `semantically-equivalent` function now diverging is a regression.
5. **Prioritized contributor backlog (implemented as side effect)** — `implementation_pending: true` entries ranked by number of dialect pairs affected = highest-leverage fixes.
6. **Release notes generation (future)** — diff registry state before/after a SQLGlot release; auto-generate "Newly validated" and "Known regressions".
7. **Public trust artifact (future)** — publish the registry as a live coverage dashboard.
8. **Debugging aid (implemented as side effect)** — counter-examples stored per entry are a ready-made debug report: specific inputs, both outputs, natural-language explanation.

---

## Performance and Cost Optimizations

### Performance

**Parallel function agents (capped at 5)** — each function extracted from the query is independent. The orchestrator spawns up to 5 function-agents in parallel per wave. A query with 5 functions takes the time of the slowest agent; a query with 12 functions takes ≈ 3 × slowest.

**Parallel doc fetching** — within each function-agent, source and target docs are fetched simultaneously (single message, two `WebFetch` calls).

**Parallel DB execution** — within each function-agent, source and transpiled SQL run against both databases simultaneously (single message, two Bash calls, each with `timeout: 60000`).

**Crash-safe manifest** — the orchestrator updates `/tmp/see_manifest_<source>_<target>_<YYYYMMDD>.json` after every agent returns. Mid-batch failure is recoverable; re-running the skill resumes from the manifest rather than re-executing completed agents.

### Cost

**Registry cache (the biggest cost win)** — before spawning a function-agent, the orchestrator checks `semantic_registry/{source}_to_{target}.json`. If the function has `semantic_status = semantically-equivalent` and `last_run` within 7 days, the agent is skipped entirely — no doc fetch, no DB calls, no LLM tokens.

**Sonnet model for function-agents** — function-agents are tool-orchestration heavy, not reasoning-heavy. They use `model: "sonnet"`, not Opus. Lower per-token cost, faster wall time.

**Batched test cases per function** — all cases for one function are packed into one SELECT with aliased columns. Each function-agent makes exactly two DB hits (source, target), regardless of case count.

**Explanation only on counter-examples** — Step 7 (natural-language explanation) is only run when at least one counter-example exists. `semantically-equivalent` verdicts skip Step 7 entirely.

**No shared docs cache (intentional)** — early designs proposed an orchestrator-level doc cache shared across function-agents. The current design has each agent fetch its own docs because: (a) agents run in parallel and a shared cache adds coordination complexity, (b) most queries hit different doc pages anyway, (c) `WebFetch` is cheap relative to LLM tokens. Revisit if doc-fetch cost ever dominates.

---

## Decisions

1. **Adversarial data scope** — per-function. Test data is generated for each function extracted from the query, not the query as a whole. More tractable; produces clearer counter-examples.
2. **Divergence policy** — warn only. Known divergences are surfaced in the readiness report and registry; transpilation itself is not blocked.
3. **Registry location** — main `sqlglot` repo. Live DB access is already there; registry and skill ship alongside the transpilation code.
4. **Two-tier agent structure** — orchestrator (skill) + function-agents. No separate explainer agent; explanation is Step 7 inside the function-agent that already has the docs and results in context.
5. **Sonnet for function-agents, never Opus** — workload is I/O-bound on doc fetches and DB calls, not reasoning-bound.
6. **5-parallel cap** — empirical limit balancing speed against doc-site rate limits, Anthropic API limits, and DB connection saturation.
7. **Comparison by alias name, not position** — SQLGlot may reorder or rename columns during transpilation; alias-based mapping is robust to that.
8. **No PyArrow** — Python normalization (`Decimal`, ISO 8601 strings, NULL ≡ NULL) is sufficient. PyArrow added a heavy dep without a clear win.
9. **Registry cache TTL of 7 days** — balances freshness (catch transpilation regressions reasonably soon) against re-run cost (most functions don't change weekly).
10. **Skill, not standalone CLI** — `/semantic-engine` runs inside Claude Code where the agent infrastructure already exists. A separate `python -m` CLI was considered and dropped.

---

## Demo Plan

The engine is demoed as a recorded walkthrough on a local development machine that already has live Snowflake and DuckDB access.

**Recording script:**
1. Show input: a SQL query containing a known divergence (e.g. `DATEADD` on month-end, or `GET_IGNORE_CASE` for the `not-equivalent` case).
2. Show `/semantic-engine` invocation in Claude Code.
3. Show Phase 1: function extraction, registry lookup (some hits, some unknowns), CLI precheck.
4. Show Phase 2: parallel function-agents fetching docs, building coverage tables, transpiling, executing both DBs, comparing.
5. Show counter-examples surfaced with natural-language explanation.
6. Show registry updated with `implementation_pending: true`.
7. Show Phase 3 readiness report with status icons.
8. Optional: re-run the same query, show the registry-cache hits returning instantly.

Target recording length: 3–5 minutes.

---

## Hackathon Scope (status)

| Phase | Item | Status |
|-------|------|--------|
| Day 1 AM | Function extraction via `find_all(exp.Func)` | ✅ implemented (Phase 1c of skill) |
| Day 1 AM | Doc fetch (source + dest, parallel) | ✅ implemented (function-agent Step 1) |
| Day 1 AM | Coverage table generation | ✅ implemented (Step 3 with explicit gate) |
| Day 1 AM | `exp.Anonymous` handling — generate cases, don't skip | ✅ implemented |
| Day 1 PM | Source SELECT execution via `snow sql` | ✅ implemented |
| Day 1 PM | Transpile + dest execution via `duckdb` | ✅ implemented |
| Day 1 PM | Correctness gate: SKIPPED on source error, not-equivalent on dest | ✅ implemented |
| Day 1 PM | Semantic normalization (Decimal, ISO 8601, NULL ≡ NULL) | ✅ implemented in `compare_results.py` |
| Day 2 AM | Counter-example surfacing with column-by-column diff | ✅ implemented |
| Day 2 AM | Registry write with correct `semantic_status` + `implementation_pending` | ✅ implemented |
| Day 2 AM | Full outcome matrix (sem-equiv / partial / not-equiv / unknown) | ✅ implemented |
| Day 2 PM | Natural-language explanation per counter-example | ✅ implemented (Step 7) |
| Day 2 PM | CLI / skill interface | ✅ implemented as `/semantic-engine` skill |
| Day 2 PM | End-to-end demo | ✅ recorded |

---

## Future Work

Not in current scope, but designed to fit on top:

- **Backfill from transpilation-validator Jira tickets** — populate the registry from existing pass/fail results without re-running the engine for already-validated functions. Open question: parsing contract for the existing comments.
- **CI integration** — re-run the engine on every PR for functions whose `sqlglot/dialects/*.py` changed. Surface regressions in PR comments.
- **Inline transpile-time warning** — opt-in `semantic_check=True` on `sqlglot.transpile()` that emits a `UserWarning` for `partially-equivalent` / `not-equivalent` functions.
- **Coverage dashboard** — static HTML site generated from the registry, hosted publicly as a trust artifact.
- **Project-level scan** — point the skill at a folder of SQL files (or a dbt project) and produce an aggregate readiness score.
- **Dialect selection advisor** — multi-target comparison given a query set.
- **Cross-timezone normalization in `compare_results.py`** — current regex captures the offset but does not yet rebase to UTC.
- **Dialect coverage** — only `snowflake → duckdb` is populated. Other dialect pairs have empty registry files; the engine works for any pair with CLI access.
