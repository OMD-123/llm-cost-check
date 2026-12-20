"""Write the cases to cases.json, which the TypeScript runner in js/ reads.

    python -m llm_cost_check.export_cases

cases.py stays the one place to edit a case. A test fails if cases.json is out of date.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from .cases import CASES

PATH = Path(__file__).resolve().parent.parent / "cases.json"


def render() -> str:
    return json.dumps([asdict(c) for c in CASES], indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    PATH.write_text(render(), encoding="utf-8", newline="\n")
