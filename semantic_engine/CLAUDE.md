# Semantic Equivalence Engine — Codebase Instructions

## What This Module Does

Validates semantic equivalence of SQL function transpilation between dialect pairs. Given a query and a source → target dialect, it extracts all functions, fetches real dialect docs, generates adversarial test cases, executes them on both databases, compares results, and writes a verdict to `semantic_registry/`.

This module is a **Claude Code skill** invoked via `/semantic-engine`. It is not a standalone Python program. The orchestration logic lives in `.claude/skills/semantic-engine/SKILL.md`.

---

## Folder Layout

```
semantic_engine/
  agents/
    function-agent.md    # sub-agent: owns full pipeline for one function — fetches docs, builds cases, runs both DBs in parallel, compares, writes verdict
  context/
    dialects.md          # docs URLs + CLI commands per dialect — source of truth
  tools/
    compare_results.py   # CLI: normalize + compare source vs target result dicts
    registry.py          # CLI: read/write semantic_registry/*.json
  CLAUDE.md              # this file

semantic_registry/
  snowflake_to_duckdb.json   # registry for one dialect pair — keyed by function name

.claude/skills/semantic-engine/
  SKILL.md               # skill entry point — orchestrator instructions Claude follows
```

---

## Agent Roles

| Agent | Subagent type | Model | Spawned when | Does |
|-------|---------------|-------|--------------|------|
| function-agent | `general-purpose` | `sonnet` (forced) | Once per function — waves of 5 parallel | Owns full pipeline: parallel doc fetch (source + dest), generates adversarial SELECT, transpiles, runs both DBs in parallel, compares, writes registry |

There is no separate docs researcher or explainer — both are steps inside the function-agent (Step 1 and Step 7 respectively). Each function-agent fetches its own docs in parallel with all other agents.

**Model rule: every Agent spawn must pass `model: "sonnet"`.** Function-agents are tool-orchestration heavy, not reasoning-heavy — Sonnet handles the workload at lower cost and faster wall time than Opus.

---

## Tool Contracts

### `tools/compare_results.py`

```bash
python3 semantic_engine/tools/compare_results.py \
  --source-results '{"alias1": "value1", "alias2": null}' \
  --target-results '{"alias1": "value2", "alias2": null}'
```

Output (stdout, JSON):
```json
{
  "matches": ["alias2"],
  "counter_examples": [{"alias": "alias1", "source": "value1", "target": "value2"}],
  "match_count": 1,
  "total_count": 2,
  "match_pct": 50
}
```

Normalization applied before comparison:
- Dates/timestamps → ISO 8601 string, UTC-normalized
- Numerics → `decimal.Decimal` (no float precision noise)
- Strings → trailing whitespace stripped
- NULL on both sides → MATCH

### `tools/registry.py`

```bash
# Read one function's entry
python3 semantic_engine/tools/registry.py read snowflake duckdb DATEADD

# Write a verdict
python3 semantic_engine/tools/registry.py write snowflake duckdb DATEADD '{"semantic_status": "partially-equivalent", ...}'

# List all entries for a dialect pair
python3 semantic_engine/tools/registry.py list snowflake duckdb
```

Registry files live at `semantic_registry/{source}_to_{target}.json` relative to the repo root.

---

## Registry Schema

One JSON file per dialect pair. Keyed by function name (uppercase):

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
  }
}
```

`semantic_status` values:
- `semantically-equivalent` — all test cases match, no known divergences
- `partially-equivalent` — at least one counter-example found (some inputs match, others diverge)
- `not-equivalent` — transpiled SQL errors on target (function missing or syntax error) — no inputs produce a comparable result
- `unknown` — engine has not produced a verdict yet (never run, docs not found, or CLI timeout)

`implementation_pending: true` whenever `semantic_status` is `partially-equivalent` or `not-equivalent`. This is the auto-generated work queue for SQLGlot developers.

---

## Cache Files (written to /tmp)

| File | Written by | Content |
|------|-----------|---------|
| `/tmp/see_coverage_{FUNCTION}.txt` | function-agent | Argument coverage table + checklist |
| `/tmp/see_manifest_{src}_{dst}_{date}.json` | orchestrator | Run state — crash-safe, written after every phase |

---

## Rules

1. **Never hardcode dialect behavior** — all docs URLs and CLI commands come from `context/dialects.md`. Adding a new dialect = one row in that file.

2. **Never skip `exp.Anonymous` functions** — they are the primary gap-discovery target. Generate test cases and let execution results determine the outcome.

3. **Registry is the cache** — always check registry before spawning a function-agent. `semantically-equivalent` entries with `last_run` within 7 days are returned instantly with no DB calls.

4. **Two DB hits per function** — all test cases for one function are packed into a single SELECT. One call to source, one call to target. No per-case queries.

5. **Never abort on partial errors** — if some aliases error on the source, mark them SKIPPED and continue. The batch result reflects all other aliases.

6. **Comparison is by alias name, not position** — SQLGlot may reorder or rename columns during transpilation. Always map by alias.

7. **NULL on both sides = MATCH** — do not flag as a counter-example. If source returns NULL and target returns a value (or vice versa), that is a real divergence.

8. **Registry is never manually edited** — it is always the output of the most recent engine run. Engineers action `implementation_pending: true` entries by fixing the SQLGlot transpilation, then re-running the engine.

9. **All spawned agents use `model: "sonnet"`** — orchestrator must pass this on every Agent tool call. Default (Opus) is wrong for this skill: agents are I/O-bound on doc fetches and DB calls, not reasoning-bound.

10. **Bash timeouts mandatory** — every `snow`, `duckdb`, `psql`, etc. invocation must set `timeout: 60000`. Without this, an unauthenticated CLI hangs the agent until the conversation context is killed.

11. **Concurrency cap of 5 parallel agents** — N > 5 functions are spawned in waves of 5. Prevents doc-site rate limits, Anthropic API limits, and DB connection saturation.

12. **Never inline SQL in shell commands** — write to `/tmp/see_src_query_{FUNC}.sql` and `/tmp/see_dest_query_{FUNC}.sql`, then `snow sql -f file.sql` or `duckdb < file.sql`. Inline `-q "..."` breaks the moment SQL contains `'literal'`.
