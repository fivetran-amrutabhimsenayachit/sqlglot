"""
Normalize and compare source vs target SQL result dicts.

Usage:
    python3 semantic_engine/tools/compare_results.py \
      --source-results '{"alias1": "2024-01-31", "alias2": null}' \
      --target-results '{"alias1": "2024-01-28", "alias2": null}'

Output (stdout, JSON):
    {
      "matches": ["alias2"],
      "counter_examples": [{"alias": "alias1", "source": "2024-01-31", "target": "2024-01-28"}],
      "match_count": 1,
      "total_count": 2,
      "match_pct": 50
    }
"""

import argparse
import json
import re
from decimal import Decimal, InvalidOperation


_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_ISO_DATETIME = re.compile(
    r"^(?P<date>\d{4}-\d{2}-\d{2})[T ](?P<time>\d{2}:\d{2}:\d{2})(?P<frac>\.\d+)?(?P<tz>[+-]\d{2}:?\d{2}|Z|UTC)?$"
)


def _normalize_decimal(value: str):
    try:
        return Decimal(value).normalize()
    except InvalidOperation:
        return None


def _normalize(value):
    if value is None:
        return None

    if isinstance(value, bool):
        return value

    if isinstance(value, (int, float)):
        return Decimal(str(value)).normalize()

    if not isinstance(value, str):
        return str(value)

    stripped = value.strip()

    if _ISO_DATE.match(stripped):
        return stripped

    dt_match = _ISO_DATETIME.match(stripped)
    if dt_match:
        date_part = dt_match.group("date")
        time_part = dt_match.group("time")
        frac = dt_match.group("frac") or ""

        # TIMESTAMP @ midnight (with only-zero fractional seconds) ≡ DATE
        if time_part == "00:00:00" and (not frac or set(frac) <= {".", "0"}):
            return date_part

        # Strip trailing-zero fractional seconds: .000 → ""; .120 → ".12"
        if frac:
            trimmed = frac.rstrip("0")
            frac = "" if trimmed == "." else trimmed

        return f"{date_part} {time_part}{frac}"

    as_decimal = _normalize_decimal(stripped)
    if as_decimal is not None:
        return as_decimal

    return stripped


def compare(source_results: dict, target_results: dict) -> dict:
    all_aliases = sorted(set(source_results) | set(target_results))
    matches = []
    counter_examples = []

    for alias in all_aliases:
        src_raw = source_results.get(alias)
        tgt_raw = target_results.get(alias)

        src = _normalize(src_raw)
        tgt = _normalize(tgt_raw)

        if src is None and tgt is None:
            matches.append(alias)
        elif src == tgt:
            matches.append(alias)
        else:
            counter_examples.append(
                {
                    "alias": alias,
                    "source": src_raw,
                    "target": tgt_raw,
                }
            )

    total = len(all_aliases)
    match_count = len(matches)
    match_pct = round(100 * match_count / total) if total > 0 else 0

    return {
        "matches": matches,
        "counter_examples": counter_examples,
        "match_count": match_count,
        "total_count": total,
        "match_pct": match_pct,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-results", required=True)
    parser.add_argument("--target-results", required=True)
    args = parser.parse_args()

    source = json.loads(args.source_results)
    target = json.loads(args.target_results)
    result = compare(source, target)
    print(json.dumps(result, default=str))


if __name__ == "__main__":
    main()
