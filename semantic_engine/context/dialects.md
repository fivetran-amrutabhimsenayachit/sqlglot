# Dialect Reference

Used by `agents/function-agent.md` to resolve CLI commands, doc URLs, and doc category per dialect.

The **Docs Category** column groups functions to a category index page when no per-function page exists. Each function-agent fetches its own source + destination pages in parallel — there is no shared cross-agent cache.

| Dialect    | SQLGlot ID  | CLI Command                             | Docs Category | Function Docs URL |
|------------|-------------|-----------------------------------------|---------------|-------------------|
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | string        | https://docs.snowflake.com/en/sql-reference/functions-string |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | date          | https://docs.snowflake.com/en/sql-reference/functions-date-time |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | numeric       | https://docs.snowflake.com/en/sql-reference/functions-numeric |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | array         | https://docs.snowflake.com/en/sql-reference/functions-array |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | json          | https://docs.snowflake.com/en/sql-reference/functions-semistructured |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | conditional   | https://docs.snowflake.com/en/sql-reference/functions-conditional-expression |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | aggregate     | https://docs.snowflake.com/en/sql-reference/functions-aggregation |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | window        | https://docs.snowflake.com/en/sql-reference/functions-analytic |
| Snowflake  | `snowflake` | `snow sql -q "<query>"`                 | conversion    | https://docs.snowflake.com/en/sql-reference/functions-conversion |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | string        | https://duckdb.org/docs/stable/sql/functions/char |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | date          | https://duckdb.org/docs/stable/sql/functions/date |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | numeric       | https://duckdb.org/docs/stable/sql/functions/numeric |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | array         | https://duckdb.org/docs/stable/sql/functions/list |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | json          | https://duckdb.org/docs/stable/sql/functions/json |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | conditional   | https://duckdb.org/docs/stable/sql/expressions/case |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | aggregate     | https://duckdb.org/docs/stable/sql/functions/aggregates |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | window        | https://duckdb.org/docs/stable/sql/functions/window_functions |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | conversion    | https://duckdb.org/docs/stable/sql/expressions/cast |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | timestamp     | https://duckdb.org/docs/stable/sql/functions/timestamp |
| DuckDB     | `duckdb`    | `duckdb -c "<query>"`                   | struct        | https://duckdb.org/docs/stable/sql/functions/struct |
| Databricks | `databricks`| `databricks sql --query "<query>"`      | all           | https://docs.databricks.com/aws/en/sql/language-manual/sql-ref-functions |
| Spark      | `spark`     | `spark-sql -e "<query>"`                | all           | https://spark.apache.org/docs/latest/sql-ref-functions.html |
| BigQuery   | `bigquery`  | `bq query --nouse_legacy_sql "<query>"` | all           | https://cloud.google.com/bigquery/docs/reference/standard-sql/functions-and-operators |
| Redshift   | `redshift`  | `psql -d postgres -c "<query>"`         | all           | https://docs.aws.amazon.com/redshift/latest/dg/operators-functions.html |
| Postgres   | `postgres`  | `psql -c "<query>"`                     | all           | https://www.postgresql.org/docs/current/functions.html |
| TSQL       | `tsql`      | `sqlcmd -Q "<query>"`                   | all           | https://learn.microsoft.com/en-us/sql/t-sql/functions/functions |
| Trino      | `trino`     | `trino --execute "<query>"`             | all           | https://trino.io/docs/current/functions.html |

## Category Lookup

When a function's category is not obvious, classify by its primary input/output type:
- **string** — operates on VARCHAR/TEXT (LENGTH, SUBSTR, TRANSLATE, SOUNDEX, REGEXP_REPLACE, ...)
- **numeric** — operates on numbers (ROUND, CEIL, ABS, MOD, ...)
- **date** — operates on DATE/TIMESTAMP (DATEADD, DATEDIFF, DATE_TRUNC, ...)
- **timestamp** — operates on TIMESTAMP with timezone (CONVERT_TIMEZONE, TIMESTAMP_NTZ, ...)
- **array** — operates on ARRAY/LIST (ARRAY_AGG, ARRAY_CONTAINS, FLATTEN, ...)
- **json** — operates on JSON/VARIANT/OBJECT (PARSE_JSON, GET_PATH, OBJECT_CONSTRUCT, ...)
- **conditional** — control flow (CASE, IFF, NULLIF, COALESCE, DECODE, ...)
- **aggregate** — aggregate functions (COUNT, SUM, LISTAGG, ...)
- **window** — analytic/window functions (ROW_NUMBER, RANK, LAG, LEAD, ...)
- **conversion** — type conversion (CAST, TRY_CAST, TO_NUMBER, TO_DATE, ...)
- **struct** — operates on STRUCT/OBJECT (OBJECT_KEYS, GET, ...)

When unsure, fetch the per-function page first. If no per-function page exists, check the top-level functions index.

## Local Substitutes

When a managed cloud DB is unreachable (no AWS account, no cluster, network blocked), a local stand-in can be used for execution-side validation. Doc fetches always go to the real dialect's docs.

| Dialect    | Local stand-in              | CLI                  | Safe for                                                                                          | NOT safe for                                                                                                                       |
|------------|-----------------------------|----------------------|---------------------------------------------------------------------------------------------------|------------------------------------------------------------------------------------------------------------------------------------|
| Redshift   | local Postgres 12+ via Homebrew | `psql -d postgres -f "<file>"` | Portable SQL: `LENGTH`, `UPPER`/`LOWER`, `SUBSTRING`, `TRIM`, `POSITION`, `COALESCE`, basic math, `CHAR(n)`/`VARCHAR(n)` semantics, ANSI date functions | Redshift extensions: `DATEADD`, `DATEDIFF`, `GETDATE()`, `SYSDATE`, `CONVERT_TIMEZONE`, `LISTAGG`, `JSON_PARSE`, `SUPER` type, `APPROXIMATE`, `RATIO_TO_REPORT`, distkey/sortkey-affected behavior |

Rules when using a local stand-in:
1. Fetch docs from the **real dialect's** URL (e.g. Redshift docs URL above), not the stand-in's.
2. Before executing, check the function against the "NOT safe for" column. If the function is in that list, return `semantic_status: unknown` with `note: "function requires real Redshift cluster — local Postgres stand-in does not implement this"`. Do not run on the stand-in and report the result as Redshift.
3. Before executing, also check each individual test case against the **per-input restrictions** below. Cases that fall outside the safe input class for a stand-in function must be marked `⊘ SKIPPED` with `execution_host_note: "<input class> outside stand-in safe range"`. Do **not** report the stand-in's result as Redshift's, and do **not** silently drop the case based on docs interpretation — record it as SKIPPED so the verdict is deterministic across runs.
4. Record `execution_host: "postgres-local-as-redshift"` in the verdict so downstream readers know the result is a proxy execution.

### Per-input restrictions on local Postgres stand-in (Redshift)

Some functions on the "Safe for" list are only faithful to Redshift for a subset of inputs. The stand-in's locale/collation, default encoding, and Postgres-specific quirks diverge from Redshift on the inputs flagged below. Function-agents must pre-mark these cases SKIPPED before running the source query.

| Function | Safe input class | Unsafe input class — pre-mark SKIPPED |
|----------|------------------|---------------------------------------|
| `UPPER`, `LOWER`, `INITCAP` | ASCII strings (codepoints ≤ 0x7F) | Non-ASCII / accented / multibyte UTF-8 strings — Postgres default C locale leaves extended Latin unchanged; Redshift natively case-folds UTF-8. Cases like `UPPER('café')` will produce a stand-in result that is neither Redshift nor DuckDB. |
| `LENGTH`, `LEN`, `CHAR_LENGTH` | VARCHAR / TEXT inputs of any length; CHAR(n) padded inputs (Postgres and Redshift agree on stripping trailing pad — divergence with DuckDB is real) | None currently — flagged divergences vs DuckDB are real Redshift behavior |
| `SUBSTRING` | Positive start, ANSI-form `FROM ... FOR ...` | None currently — Postgres and Redshift both adjust length when start ≤ 0 (real divergence vs DuckDB) |
| `SPLIT_PART` | field ≥ 1; non-empty delimiter; non-NULL inputs | **field = 0**: Redshift/Postgres raise "field position must not be zero" — batching this case aborts the entire source query. **field < 0**: same error. **empty delimiter `''`**: Postgres raises "empty delimiter is not allowed"; Redshift behavior may differ — requires real cluster. Pre-mark all three SKIPPED individually so they appear in `skipped_cases` rather than crashing the batch. |

When adding a new function to the "Safe for" list, audit it for: locale/collation sensitivity, encoding assumptions, and any documented Redshift-specific extensions to the ANSI behavior. If any apply, add a row above with the unsafe input class.

To start the Redshift stand-in on macOS: `brew services start postgresql@14`. Verify with `psql -d postgres -c "SELECT 1"`. Always use `-d postgres` explicitly — do not rely on `$REDSHIFT_URL` or default connection heuristics, as env var availability varies across parallel agents.
