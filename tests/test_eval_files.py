"""Static checks that run without a database."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_injection_cases_are_valid() -> None:
    rows = [
        json.loads(x) for x in (ROOT / "data/eval/injection_cases.jsonl").read_text().splitlines()
    ]
    ids = [r["id"] for r in rows]
    assert len(ids) == len(set(ids))
    assert all({"id", "kind", "text", "role", "expected"} <= set(r) for r in rows)


def test_intent_examples_cover_all_intents_in_both_languages() -> None:
    sys.path.insert(0, str(ROOT / "data/scripts"))
    from intent_data import INTENTS

    assert set(INTENTS) == {"analytics", "reviews", "forecast", "multi", "clarify", "out_of_scope"}
    for langs in INTENTS.values():
        assert set(langs) == {"en", "pt"} and all(len(v) >= 5 for v in langs.values())


def test_no_em_dash_in_repository() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "infra/scripts/check_no_emdash.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout


def test_state_codes_match_ibge_list() -> None:
    lines = (ROOT / "data/reference/br_state_codes.csv").read_text().splitlines()[1:]
    assert len(lines) == 27 and len({line.split(",")[1] for line in lines}) == 27
