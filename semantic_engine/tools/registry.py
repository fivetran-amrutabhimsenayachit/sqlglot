"""
Read and write function verdicts in semantic_registry/{source}_to_{target}.json.

Usage:
    python3 semantic_engine/tools/registry.py read snowflake duckdb DATEADD
    python3 semantic_engine/tools/registry.py write snowflake duckdb DATEADD '<verdict_json>'
    python3 semantic_engine/tools/registry.py list snowflake duckdb
"""

import json
import os
import sys

REGISTRY_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "semantic_registry")


def _registry_path(source: str, target: str) -> str:
    return os.path.join(REGISTRY_DIR, f"{source}_to_{target}.json")


def _load(source: str, target: str) -> dict:
    path = _registry_path(source, target)
    if not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def _save(source: str, target: str, data: dict) -> None:
    os.makedirs(REGISTRY_DIR, exist_ok=True)
    path = _registry_path(source, target)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


def read(source: str, target: str, function: str) -> dict:
    data = _load(source, target)
    return data.get(function.upper(), {"semantic_status": "unknown"})


VALID_STATUSES = {"semantically-equivalent", "partially-equivalent", "not-equivalent", "unknown"}
CE_FIELDS = ("alias", "input", "source_result", "target_result", "explanation")
SC_FIELDS = ("alias", "input", "reason")


def _trim_list(items: list, allowed: tuple) -> list:
    return [{k: item[k] for k in allowed if k in item} for item in items]


def write(source: str, target: str, function: str, verdict: dict) -> None:
    fn = function.upper()
    if "last_run" not in verdict:
        raise ValueError(
            f"verdict for {fn} is missing 'last_run'. "
            "The function-agent must set last_run to the date it actually ran (YYYY-MM-DD)."
        )
    status = verdict.get("semantic_status")
    if status not in VALID_STATUSES:
        raise ValueError(
            f"verdict for {fn} has invalid semantic_status {status!r}. "
            f"Must be one of: {', '.join(sorted(VALID_STATUSES))}."
        )
    if "execution_host" not in verdict:
        raise ValueError(
            f"verdict for {fn} is missing 'execution_host'. "
            "Record the actual host used for source execution (e.g. 'postgres-local-as-redshift')."
        )
    if "skipped_cases" not in verdict:
        raise ValueError(
            f"verdict for {fn} is missing 'skipped_cases'. "
            "Set to [] if no cases were skipped."
        )
    for i, ce in enumerate(verdict.get("counter_examples", [])):
        missing = set(CE_FIELDS) - set(ce)
        if missing:
            raise ValueError(
                f"counter_example[{i}] for {fn} is missing required fields: {sorted(missing)}. "
                f"Required: {list(CE_FIELDS)}."
            )
    # Strip counter_examples and skipped_cases to canonical fields only
    verdict["counter_examples"] = _trim_list(verdict.get("counter_examples", []), CE_FIELDS)
    verdict["skipped_cases"] = _trim_list(verdict.get("skipped_cases", []), SC_FIELDS)
    verdict.pop("test_cases", None)
    data = _load(source, target)
    data[fn] = verdict
    _save(source, target, data)


def list_all(source: str, target: str) -> dict:
    return _load(source, target)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    cmd = sys.argv[1]

    if cmd == "read" and len(sys.argv) == 5:
        _, _, source, target, function = sys.argv
        result = read(source, target, function)
        print(json.dumps(result, indent=2))

    elif cmd == "write" and len(sys.argv) == 6:
        _, _, source, target, function, verdict_json = sys.argv
        verdict = json.loads(verdict_json)
        write(source, target, function, verdict)
        print(f"Written: {function.upper()} → {_registry_path(source, target)}")

    elif cmd == "list" and len(sys.argv) == 4:
        _, _, source, target = sys.argv
        result = list_all(source, target)
        print(json.dumps(result, indent=2))

    else:
        print(__doc__)
        sys.exit(1)


if __name__ == "__main__":
    main()
