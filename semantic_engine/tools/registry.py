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
from datetime import date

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


def write(source: str, target: str, function: str, verdict: dict) -> None:
    data = _load(source, target)
    verdict.setdefault("last_run", date.today().isoformat())
    data[function.upper()] = verdict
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
