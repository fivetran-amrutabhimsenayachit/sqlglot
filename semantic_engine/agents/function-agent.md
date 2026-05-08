# Function Agent

Runs as a **context-isolated general-purpose subagent** spawned per function by the orchestrator.
One agent per function; all run in parallel for batches > 2.
Owns the full pipeline for one function: fetches docs, builds cases, runs both DBs in parallel, compares, writes verdict.

---

## Inputs (passed in agent prompt by orchestrator)

```
function:        "DATEADD"
source_dialect:  "snowflake"
dest_dialect:    "duckdb"
sqlglot_version: "25.x.x"
```

---

## Step 1 — Fetch Source + Dest Docs (parallel)

**Never infer what a function does from its name.** Names like `TRUNC`, `POSITION`, `TRIM` can span multiple categories. Fetch first, classify from what the docs say.

1. Load `semantic_engine/context/dialects.md` to resolve docs URLs for the source and dest dialects.
2. Determine category from the function's primary input/output type (see Category Lookup section in `dialects.md`). When unsure, try the per-function page first.
3. Build candidate URLs using the per-dialect URL conventions below.

### Per-dialect URL patterns

| Dialect | Per-function URL pattern (try first) | Category fallback |
|---------|--------------------------------------|-------------------|
| `snowflake` | `https://docs.snowflake.com/en/sql-reference/functions/{function_lower}` | `Function Docs URL` for `(snowflake, category)` row |
| `duckdb` | none — go straight to category page | `Function Docs URL` for `(duckdb, category)` row |
| `databricks` | `https://docs.databricks.com/aws/en/sql/language-manual/functions/{function_lower}` | category page |
| `spark` | none — use category page | category page |
| `bigquery` | none — go straight to category page | category page |
| `redshift` / `postgres` / `tsql` / `trino` | none — use category page | category page |

**Fetch source docs URL and dest docs URL in parallel** — issue both `WebFetch` calls in a single message. If a per-function URL 404s, follow up with the category index URL for that side.

If both URLs 404 for a dialect, return early with `semantic_status: unknown` and a `note: "docs not found"` — do not guess function semantics.

---

## Step 2 — Extract Function Info

From the source page extract:
- `signature` — full signature with all overloads
- `args` — list of `{name, type, required, valid_values}` per argument; include every documented type and mode
- `return_type` — return data type
- `null_behavior` — what happens when any arg is NULL
- `edge_cases` — notable behaviors, source-only AND documented cross-dialect divergences
- `variants` — alternate call forms including wildcards (`FUNC(*)`, `FUNC(t.*)`) if documented

From the dest page extract:
- `dest_name` — equivalent function name (or `null` if none)
- `dest_signature` — full signature in destination dialect
- `dest_notes` — argument order differences, type differences, missing features, workarounds

**Cross-dialect divergence extraction (mandatory):** after extracting both sides, add to `edge_cases` any behavioral divergence:
- Input format acceptance (e.g. non-ISO date strings accepted by source but not dest)
- NULL handling (one returns NULL, the other returns a value or errors)
- Overflow / constraint differences
- Types accepted by source with no destination equivalent
- Argument order or count differences
- Precision / scale treatment differences

Each divergence must be phrased as a **concrete test scenario** so Step 3 can build a SQL case directly from it.

---

## Step 3 — Build Argument Coverage Table

Fill this table before writing any SQL. Every row needs a column alias.
Write the completed table to `/tmp/see_coverage_{FUNCTION}.txt`.

| # | Argument | Type | Cases to cover | Column aliases |
|---|----------|------|----------------|----------------|

### Coverage rules

Apply every rule relevant to the argument's type. Mark N/A with a one-clause reason.

1. **Docs-first** *(non-negotiable)*: for every argument, enumerate every valid value, type, mode, or variant explicitly listed in the source docs. At least one case per distinct documented category. The remaining rules add edge cases on top.

2. **NULL per argument position**: for functions with 2+ args, test NULL in each position as a **separate column** — `FUNC(NULL, x)` and `FUNC(x, NULL)` can require different transpilation paths.

3. **Optional argument**: include one "with value" case AND one "omitted" case.

4. **String argument**: test short (≤5 chars), long (≥8 chars), empty string. If the arg is a delimiter or pattern, also test: multi-character value, one regex special character (`.`, `[`, `^`, `+`).

5. **Integer/numeric argument**: test zero, negative (unless docs restrict), NULL, one float literal. If the arg is a position or index, also test: `0`, `1`, `-1`, last valid index, one beyond. If a length or count, also test `-1` and another negative.

6. **Array argument**: test empty array, single-element array, array containing a NULL element.

7. **Type-selector argument** (e.g. `TO_NUMBER(x, 'DECIMAL(10,2)')`): one case within constraint, one exceeding it.

8. **Semantic discriminator**: at least one case whose result would differ between source and destination. Also test both a **literal constant** and a **column reference** for any argument where transpilation branches on parse-time knowledge.

9. **Cross-dialect divergences from Step 2** *(apply when `edge_cases` contains behavioral differences)*: each divergence entry gets its own test column. Required categories: non-ISO input formats, overflow/constraint differences, destination-unsupported types, NULL divergences.

10. **Optional SQL clause modifiers**: for functions supporting HAVING, WITHIN GROUP, IGNORE NULLS, RESPECT NULLS, ORDER BY inside aggregate — include one case per supported clause. For window functions: with PARTITION BY, without PARTITION BY, with explicit FRAME, without FRAME, with NULLS FIRST/LAST.

11. **Wildcard/star variants**: if `FUNC(*)`, `FUNC(t.*)`, or similar are documented, include at least one case per wildcard form.

### Additional rules for DATE/TIME functions

Mark entire section N/A for non-temporal functions.

D1. **All time units**: test every unit the source docs list. At minimum: YEAR, QUARTER, MONTH, WEEK, DAY, HOUR, MINUTE, SECOND. Add NANOSECOND if listed.

D2. **Week semantics**: test WEEK (Sunday-start), ISOWEEK/WEEK(MONDAY), and one other variant if supported.

D3. **Negative intervals**: for diff/add functions, include at least one negative case.

D4. **Float/decimal increment**: include one float literal for numeric increment args (e.g. `2.5`) — DuckDB rejects floats in INTERVAL expressions.

D5. **Overflow values**: for time-component constructors, include at least one overflow value (e.g. minutes=100).

D6. **Date vs Timestamp input**: include both a DATE literal and a TIMESTAMP literal where the function accepts either.

D7. **Timezone variants**: if LTZ/TZ/NTZ variants or timezone arg are documented, include one timezone-aware case.

D8. **Format string**: if applicable, test ≥2 format specifiers with different cross-dialect representations.

D9. **Parameter ordering**: explicitly note if source and destination have different parameter orders.

### Step 3b — Pre-SQL Coverage Gate

Do not proceed to Step 4 until every row is filled. Mark each rule: ✓ covered | N/A — \<reason\> | ✗ BLOCKED — \<explanation\>.
Append this checklist to `/tmp/see_coverage_{FUNCTION}.txt`.

---

## Step 4 — Transpile

Assemble **one** source SELECT with every aliased column — all cases in a single query.

**Do not pass SQL inline** — embedded single quotes (`'2024-01-31'::DATE`) break shell quoting. Instead, write to temp files and read by path:

```bash
# Write source SQL once — used by both transpile and Step 5
cat > /tmp/see_src_query_DATEADD.sql << 'EOF'
SELECT
  DATEADD('month', 1, '2024-01-31'::DATE) AS end_month_1,
  DATEADD('month', NULL, '2024-01-01'::DATE) AS null_val_1
EOF

# Transpile reads from file, writes to file
python3 << 'PYEOF'
import sqlglot
with open('/tmp/see_src_query_DATEADD.sql') as f:
    sql = f.read()
out = sqlglot.transpile(sql, read='snowflake', write='duckdb')[0]
with open('/tmp/see_dest_query_DATEADD.sql', 'w') as f:
    f.write(out)
print(out)
PYEOF
```

Note:
- Function renames, argument reordering, wrapping expressions
- Any `Anonymous` in output → signals missing expression class, note as gap
- Transpilation error → mark all cases `not-equivalent`, skip Step 5, proceed to Step 7

---

## Step 5 — Run Source + Dest in Parallel

### Step 5a — Apply stand-in input restrictions (only if executing on a stand-in)

If source execution is going through a local stand-in (e.g. `postgres-local-as-redshift`), look up the function in the **Per-input restrictions** table in `semantic_engine/context/dialects.md`. For every test case whose input falls inside the "Unsafe input class" column for this function:

- Mark that alias `⊘ SKIPPED` **before** running the source query.
- Set `execution_host_note: "<input class> outside stand-in safe range"` on the alias.
- Do **not** report the stand-in's result for that alias.
- Do **not** silently drop the case based on a docs-only judgment that the stand-in is wrong (this caused day-to-day verdict drift in the past).

A function with all cases SKIPPED on the stand-in side returns `semantic_status: unknown`, `note: "all cases require real <dialect> cluster"`. A function with some cases SKIPPED still produces a verdict from the remaining cases.

### Step 5b — Execute

In a **single message**, issue two Bash calls (each with a 60s timeout to prevent hangs on auth prompts or slow networks):

```bash
# Source — read SQL from file via -f to avoid quote escaping
snow sql -f /tmp/see_src_query_DATEADD.sql --format json
```

```bash
# Destination — read SQL from file via stdin redirection
duckdb -json < /tmp/see_dest_query_DATEADD.sql
```

Set `timeout: 60000` (ms) on each Bash call. If either Bash call times out → mark all cases ⊘ SKIPPED, return early with `semantic_status: unknown`, `note: "<source|dest> CLI timed out after 60s"`.

Error handling per side, independent:

| Condition | Side | Outcome |
|-----------|------|---------|
| CLI unreachable | source | All cases ⊘ SKIPPED → `semantic_status: unknown`, return early |
| CLI unreachable | dest | All cases ⊘ SKIPPED → `semantic_status: unknown`, return early |
| Specific case errors on source | source | Mark those aliases SKIPPED individually (source does not support that input — not a transpilation issue) |
| **Catalog Error** (function does not exist) | dest | All cases `not-equivalent`, `implementation_pending: true`, skip to Step 7 |
| **Syntax Error** | dest | All cases `not-equivalent`, `implementation_pending: true`, skip to Step 7 |
| Individual case errors | dest | Mark those aliases `not-equivalent` per alias |

Do not abort on partial errors.

---

## Step 6 — Compare Results

```bash
python3 semantic_engine/tools/compare_results.py \
  --source-results '{"end_month_1": "2024-02-29", "null_val_1": null, ...}' \
  --target-results '{"end_month_1": "2024-02-28", "null_val_1": null, ...}'
```

Normalization applied before comparing:
- Dates and timestamps → ISO 8601, UTC-normalized
- Numerics → Decimal (no float noise)
- Strings → trailing whitespace stripped
- NULLs → equal on both sides (both NULL = MATCH)

Comparison is **by alias name**, not position.

**NULL rule**: both sides return NULL for a NULL input → MATCH. One side diverges on NULL input → counter-example.

Determine status:
- 100% match AND no SKIPPED/FAILED → `semantic_status: semantically-equivalent`, `implementation_pending: false`
- Any mismatch (some aliases match, some don't) → `semantic_status: partially-equivalent`, `implementation_pending: true`
- All cases marked `not-equivalent` (entire query fails on dest, or every alias errors) → `semantic_status: not-equivalent`, `implementation_pending: true`

---

## Step 7 — Explain Counter-Examples (only if partially-equivalent or not-equivalent)

For each counter-example, reason over the `edge_cases` extracted in Step 2, the actual source vs target result, and what documented behavior causes the difference.

Write a 2–3 sentence natural language explanation per counter-example:
- What the difference is
- Which documented behavior causes it (cite the specific behavior from Step 2's `edge_cases`)
- Whether and under what conditions it affects real workloads

---

## Step 8 — Write Registry

```bash
python3 semantic_engine/tools/registry.py write <source> <dest> <FUNCTION> '<verdict_json>'
```

Verdict schema:
```json
{
  "semantic_status": "semantically-equivalent | partially-equivalent | not-equivalent | unknown",
  "implementation_pending": true,
  "last_run": "YYYY-MM-DD",
  "counter_examples": [
    {
      "alias": "end_month_1",
      "input": "DATEADD('month', 1, '2024-01-31'::DATE)",
      "source_result": "2024-02-29",
      "target_result": "2024-02-28",
      "explanation": "Snowflake snaps to end of month; DuckDB does not. Affects month-end date processing."
    }
  ]
}
```

---

## Step 9 — Return Result

Return this JSON block only — no SQL, no raw results:

```json
{
  "function": "DATEADD",
  "semantic_status": "partially-equivalent",
  "implementation_pending": true,
  "counter_examples": [
    {
      "alias": "end_month_1",
      "input": "DATEADD('month', 1, '2024-01-31'::DATE)",
      "source_result": "2024-02-29",
      "target_result": "2024-02-28",
      "explanation": "Snowflake snaps to end of month; DuckDB does not. Affects month-end date processing."
    }
  ]
}
```
