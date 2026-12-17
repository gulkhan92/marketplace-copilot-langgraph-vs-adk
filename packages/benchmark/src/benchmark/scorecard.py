"""The qualitative scorecard: loading, validation and weighted totals."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from agent_core.config import REPO_ROOT

PACKAGE_DIR = REPO_ROOT / "packages" / "benchmark"
SCORECARD = PACKAGE_DIR / "scorecard.yaml"
WEIGHTS = PACKAGE_DIR / "weights.yaml"
FRAMEWORKS = ("langgraph", "adk")
REQUIRED_CRITERIA = (
    "orchestration_flexibility",
    "state_and_persistence",
    "human_in_the_loop",
    "streaming",
    "error_handling_and_retries",
    "observability_and_debugging",
    "built_in_evaluation_tooling",
    "testing_ergonomics",
    "developer_experience",
    "documentation_quality",
    "api_stability",
    "local_model_friendliness",
    "security_and_identity",
    "deployment_options",
    "ecosystem_and_maturity",
    "licensing_and_vendor_neutrality",
)


class ScorecardError(ValueError):
    pass


def load(scorecard: Path = SCORECARD, weights: Path = WEIGHTS) -> dict[str, Any]:
    """The validated scorecard with weights applied. Raises ScorecardError on any defect."""
    data = yaml.safe_load(scorecard.read_text(encoding="utf-8"))["criteria"]
    weight = yaml.safe_load(weights.read_text(encoding="utf-8"))
    problems: list[str] = []
    for key in REQUIRED_CRITERIA:
        if key not in data:
            problems.append(f"missing criterion {key}")
        if key not in weight:
            problems.append(f"missing weight for {key}")
    for key in set(data) - set(REQUIRED_CRITERIA):
        problems.append(f"unknown criterion {key}")
    for key, value in weight.items():
        if not isinstance(value, int | float) or isinstance(value, bool) or value < 0:
            problems.append(f"weight of {key} must be a number >= 0")
    if sum(v for v in weight.values() if isinstance(v, int | float)) <= 0:
        problems.append("the weights sum to zero")
    for key, entry in data.items():
        for fw in FRAMEWORKS:
            cell = entry.get(fw) or {}
            score = cell.get("score")
            if not isinstance(score, int) or isinstance(score, bool) or not 1 <= score <= 5:
                problems.append(f"{key}/{fw}: score must be an integer from 1 to 5")
            if len(str(cell.get("justification", "")).strip()) < 40:
                problems.append(f"{key}/{fw}: a written justification is required")
            evidence = cell.get("evidence") or []
            if not evidence:
                problems.append(f"{key}/{fw}: evidence is required")
            for link in evidence:
                if not str(link).startswith("http") and not (REPO_ROOT / link).exists():
                    problems.append(f"{key}/{fw}: evidence path {link} does not exist")
    if problems:
        raise ScorecardError("; ".join(problems))
    return {"criteria": data, "weights": weight}


def weighted_totals(card: dict[str, Any]) -> dict[str, float]:
    weights, total = card["weights"], sum(card["weights"].values())
    return {
        fw: round(sum(card["criteria"][k][fw]["score"] * w for k, w in weights.items()) / total, 2)
        for fw in FRAMEWORKS
    }


def to_payload(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "scale": "1 (poor) to 5 (excellent)",
        "basis": "author assessment from building both adapters; not a measurement",
        "weights": card["weights"],
        "weighted_average": weighted_totals(card),
        "criteria": [
            {
                "key": key,
                "title": entry["title"],
                "weight": card["weights"][key],
                **{
                    fw: {
                        "score": entry[fw]["score"],
                        "justification": " ".join(str(entry[fw]["justification"]).split()),
                        "evidence": list(entry[fw]["evidence"]),
                    }
                    for fw in FRAMEWORKS
                },
            }
            for key, entry in card["criteria"].items()
        ],
    }
