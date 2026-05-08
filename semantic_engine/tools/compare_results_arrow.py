"""
Compare source vs target SQL result dicts.

Pipeline:
  1. Normalize each value at string level (ISO dates, midnight timestamps, decimal trailing zeros)
     so that dialect-specific formatting differences don't produce false counter-examples.
  2. If pyarrow + integration-tests are available, delegate structural comparison to
     pyarrow_tables_equal / pyarrow_table_diff from integration-tests/src/compare.py.
     Otherwise fall back to direct Python equality on the normalized values.

Usage:
    python3 semantic_engine/tools/compare_results_arrow.py \
      --source-results '{"alias1": "2024-01-31", "alias2": null}' \
      --target-results '{"alias1": "2024-01-28", "alias2": null}'

Output (stdout, JSON):
    {
      "matches": ["alias2"],
      "counter_examples": [{"alias": "alias1", "source_result": "2024-01-31", "target_result": "2024-01-28", "diff": "..."}],
      "match_count": 1,
      "total_count": 2,
      "match_pct": 50
    }

Environment:
    INTEGRATION_TESTS_PATH  Path to sqlglot-integration-tests, relative to the repo root.
                            Defaults to sqlglot-integration-tests (the git submodule).
                            If unset and the default path doesn't exist, pyarrow comparison
                            is skipped and pure-Python normalization is used instead.
"""

import argparse
import json
import os
import re
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path


_REPO_ROOT = Path(__file__).resolve().parents[2]  # sqlglot/


# ---------------------------------------------------------------------------
# Step 1 — string-level normalization
# ---------------------------------------------------------------------------

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})[T ](?P<time>\d{2}:\d{2}:\d{2})(?P<frac>\.\d+)?(?P<tz>[+-]\d{2}:?\d{2}|Z|UTC)?$"
)


def _normalize(value):
    """Normalize a raw JSON value to a canonical form before comparison."""
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value)).normalize()
    if not isinstance(value, str):
        return str(value)

    s = value.strip()

    if _ISO_DATE.match(s):
        return s

    m = _ISO_DATETIME.match(s)
    if m:
        date_part, time_part = m.group("date"), m.group("time")
        frac = m.group("frac") or ""
        if time_part == "00:00:00" and (not frac or set(frac) <= {".", "0"}):
            return date_part
        if frac:
            trimmed = frac.rstrip("0")
            frac = "" if trimmed == "." else trimmed
        return f"{date_part} {time_part}{frac}"

    try:
        return Decimal(s).normalize()
    except InvalidOperation:
        pass

    return s


# ---------------------------------------------------------------------------
# Step 2 — pyarrow structural comparison (optional, lazy-loaded)
# ---------------------------------------------------------------------------

def _try_load_pyarrow_compare():
    """
    Lazy-load pyarrow comparison utilities from integration-tests.
    Returns (tables_equal, table_diff, ComparisonOptions, pa) or None if unavailable.
    Never raises — falls back to pure-Python comparison when this returns None.
    """
    try:
        env = os.environ.get("INTEGRATION_TESTS_PATH")
        it_path = (_REPO_ROOT / env).resolve() if env else (_REPO_ROOT / "sqlglot-integration-tests")
        if not it_path.exists():
            return None
        if str(it_path) not in sys.path:
            sys.path.insert(0, str(it_path))
        import importlib
        compare_mod = importlib.import_module("src.compare")
        import pyarrow as pa
        return (
            compare_mod.pyarrow_tables_equal,
            compare_mod.pyarrow_table_diff,
            compare_mod.ComparisonOptions,
            pa,
        )
    except Exception:
        return None


def _to_arrow_str(value) -> str | None:
    """Convert a normalized value to a string suitable for pyarrow table construction."""
    if value is None:
        return None
    return str(value)


# ---------------------------------------------------------------------------
# Main comparison
# ---------------------------------------------------------------------------

def compare(source_results: dict, target_results: dict) -> dict:
    """
    Compare two flat dicts of alias → raw JSON value.
    Returns a summary with matches, counter_examples, match_count, total_count, match_pct.
    """
    all_aliases = sorted(set(source_results) | set(target_results))
    arrow_fns = _try_load_pyarrow_compare()

    matches = []
    counter_examples = []

    for alias in all_aliases:
        src_raw = source_results.get(alias)
        tgt_raw = target_results.get(alias)
        src_norm = _normalize(src_raw)
        tgt_norm = _normalize(tgt_raw)

        equal = False
        diff = None

        if arrow_fns is not None:
            tables_equal, table_diff, ComparisonOptions, pa = arrow_fns
            try:
                src_tbl = pa.table({alias: [_to_arrow_str(src_norm)]})
                tgt_tbl = pa.table({alias: [_to_arrow_str(tgt_norm)]})
                options = ComparisonOptions.default()
                equal = tables_equal(src_tbl, tgt_tbl, options=options)
                if not equal:
                    diff = table_diff(src_tbl, tgt_tbl, options=options)
            except Exception:
                # pyarrow comparison failed for this value pair — fall back to Python equality
                equal = (src_norm == tgt_norm)
        else:
            equal = (src_norm == tgt_norm)

        if equal:
            matches.append(alias)
        else:
            entry: dict = {
                "alias": alias,
                "source_result": src_raw,
                "target_result": tgt_raw,
            }
            if diff:
                entry["diff"] = diff
            counter_examples.append(entry)

    total = len(all_aliases)
    match_count = len(matches)
    return {
        "matches": matches,
        "counter_examples": counter_examples,
        "match_count": match_count,
        "total_count": total,
        "match_pct": round(100 * match_count / total) if total > 0 else 0,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-results", required=True)
    parser.add_argument("--target-results", required=True)
    args = parser.parse_args()

    source = json.loads(args.source_results)
    target = json.loads(args.target_results)
    print(json.dumps(compare(source, target), default=str))


if __name__ == "__main__":
    main()
