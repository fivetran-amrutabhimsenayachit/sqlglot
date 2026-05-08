# Semantic Equivalence Engine

Pre-migration readiness checker for SQL function transpilation across dialects.

Given a SQL query and a source → target dialect pair, the engine extracts every function from the query, fetches the official dialect docs, generates adversarial test cases, executes them on both databases, compares results, and writes a verdict to a versioned registry. Engineers see a per-function `semantically-equivalent` / `partially-equivalent` / `not-equivalent` report **before** committing to a migration path.

---

## Usage

The engine is a **Claude Code skill** invoked from inside Claude Code (not from the shell):

```
/semantic-engine --query "SELECT DATEADD('month', 1, d) FROM t" --from snowflake --to duckdb
```

| Mode | Command |
|------|---------|
| Validate every function in a query | `/semantic-engine --query "<sql>" --from <src> --to <dst>` |
| Validate a single named function | `/semantic-engine --function DATEADD --from snowflake --to duckdb` |
| Force re-run (ignore registry cache) | `/semantic-engine --refresh --query "..."` |

---

## How It Works

```
1. Extract functions          ──► sqlglot.expression.find_all(exp.Func)
2. Check registry             ──► semantically-equivalent within 7 days = instant verdict, no DB calls
3. Research docs (sub-agent)  ──► fetch SF docs + DuckDB docs, extract args/edge cases, cache
4. Validate (sub-agent × N)   ──► parallel; each function builds adversarial SELECT, runs both DBs, compares
5. Print readiness report     ──► per-function status + natural language explanations
6. Regenerate dashboard       ──► python3 semantic_engine/tools/generate_dashboard.py (automatic, path printed in summary)
```

Two DB hits per function: one packed `SELECT` on the source, one transpiled query on the target. Comparison is by column alias, after normalization (ISO 8601 dates, `Decimal` numerics, UTC timestamps, `NULL = NULL`).

`exp.Anonymous` functions (the ones SQLGlot has no dedicated class for) are **not skipped** — they are the primary target. The engine attempts execution on both sides and lets the result determine the verdict, surfacing transpilation gaps automatically.

---

## Structure

```
semantic_engine/
  CLAUDE.md                  # codebase rules + tool contracts (loaded when working in this module)
  README.md                  # this file
  agents/
    function-agent.md        # sub-agent: owns the full pipeline for one function (doc fetch → cases → both DBs → compare → verdict)
  context/
    dialects.md              # docs URLs + CLI commands per dialect — source of truth
  tools/
    compare_results.py       # CLI: normalize + compare source vs target result dicts
    registry.py              # CLI: read/write semantic_registry/*.json
    generate_dashboard.py    # CLI: generate dashboard.html from all registry files

semantic_registry/           # (repo root) versioned verdict store
  snowflake_to_duckdb.json   # one file per dialect pair, keyed by function name

semantic_engine/
  dashboard.html             # generated coverage dashboard (run generate_dashboard.py to refresh)

.claude/skills/semantic-engine/
  SKILL.md                   # skill entry point — orchestrator Claude follows
```

---

## Registry

Results live at `semantic_registry/{source}_to_{target}.json`, versioned alongside the SQLGlot code so registry updates ship in the same PR as transpilation fixes.

```json
{
  "DATEADD": {
    "semantic_status": "partially-equivalent",
    "implementation_pending": true,
    "last_run": "2026-05-07",
    "counter_examples": [
      {
        "alias": "end_month_1",
        "input": "DATEADD('month', 1, '2024-01-31'::DATE)",
        "source_result": "2024-02-29",
        "target_result": "2024-02-28",
        "explanation": "Snowflake snaps to end of month; DuckDB does not."
      }
    ]
  },
  "UPPER": {
    "semantic_status": "semantically-equivalent",
    "implementation_pending": false,
    "last_run": "2026-05-08",
    "counter_examples": [],
    "skipped_cases": [
      {
        "alias": "utf8_str",
        "input": "UPPER('café')",
        "reason": "non-ASCII string outside stand-in safe range — requires real Redshift cluster"
      }
    ]
  }
}
```

`semantic_status` values: `semantically-equivalent` · `partially-equivalent` · `not-equivalent` · `unknown`

`implementation_pending: true` whenever the status is `partially-equivalent` or `not-equivalent` — this is the auto-generated work queue for SQLGlot developers. The registry is never edited by hand; it is always the output of the most recent engine run.

### `skipped_cases`

Some test cases cannot be executed safely on a stand-in database (e.g. a local Postgres acting as Redshift) and are recorded as `skipped_cases` rather than dropped silently. Each entry has:

| Field | Description |
|-------|-------------|
| `alias` | Test case name |
| `input` | The SQL expression that was skipped |
| `reason` | Why it was skipped (e.g. non-ASCII input, dialect-specific type, requires real cluster) |

Skipped cases do **not** affect `semantic_status` — they indicate test coverage gaps, not verdicts. They are displayed in the coverage dashboard so engineers know which inputs still need validation against a real source database. A function with only skipped cases and no counter-examples can still be `semantically-equivalent` for the subset that was safely testable.

---

## Tools (called by the agents)

```bash
# Read a registry entry
python3 semantic_engine/tools/registry.py read snowflake duckdb DATEADD

# Write a verdict
python3 semantic_engine/tools/registry.py write snowflake duckdb DATEADD '<verdict_json>'

# List all entries for a dialect pair
python3 semantic_engine/tools/registry.py list snowflake duckdb

# Compare two result sets (normalized)
python3 semantic_engine/tools/compare_results.py \
  --source-results '{"alias1": "2024-02-29", "alias2": null}' \
  --target-results '{"alias1": "2024-02-28", "alias2": null}'
```

---

## Adding a New Dialect

1. Add a row to `context/dialects.md` (CLI command + docs URLs by category).
2. Create an empty `semantic_registry/{source}_to_{newdialect}.json` (or let the first run create it).

No code changes — agents read the dialect config dynamically.

---

## Prerequisites

- `sqlglot` (already a project dependency)
- `snow` CLI (Snowflake) — authenticated; see [`data:snowflake`](../.claude/skills/data/snowflake) skill
- `duckdb` CLI — `brew install duckdb` or equivalent
- Python 3.9+
