"""Engineering footprint of each adapter: lines of code, cyclomatic complexity, dependencies,
installed size and tests. All values are computed from the repository and the installed
environment, never typed.

Lines of code are counted like `cloc` does for Python: lines that are not blank, not comments and
not docstrings. `cloc` itself is used when it is on the PATH, so both numbers agree on a machine
that has it."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import tomllib
from importlib import metadata
from pathlib import Path
from typing import Any

from agent_core.config import REPO_ROOT
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ADAPTERS = {
    "langgraph": {
        "package": "agents_langgraph",
        "dist": "agents-langgraph",
        "tests": ["packages/agents_langgraph/tests", "tests/agent/test_langgraph*.py"],
    },
    "adk": {
        "package": "agents_adk",
        "dist": "agents-adk",
        "tests": ["packages/agents_adk/tests", "tests/agent/test_adk*.py"],
    },
}
SHARED = {"package": "agent_core", "dist": "agent-core"}


def python_files(directory: Path) -> list[Path]:
    return sorted(p for p in directory.rglob("*.py") if "__pycache__" not in p.parts)


def code_lines(path: Path) -> int:
    """Lines that are code: not blank, not a comment, not part of a docstring."""
    text = path.read_text(encoding="utf-8")
    skip: set[int] = set()
    try:
        tree = ast.parse(text)
    except SyntaxError:
        tree = None
    if tree is not None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
                body = node.body
                if (
                    body
                    and isinstance(body[0], ast.Expr)
                    and isinstance(body[0].value, ast.Constant)
                    and isinstance(body[0].value.value, str)
                ):
                    skip.update(range(body[0].lineno, (body[0].end_lineno or body[0].lineno) + 1))
    count = 0
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and number not in skip:
            count += 1
    return count


def lines_of_code(directory: Path) -> dict[str, int]:
    files = python_files(directory)
    cloc = shutil.which("cloc")
    if cloc and files:  # pragma: no cover - depends on the machine
        out = subprocess.run(  # noqa: S603
            [cloc, "--json", "--include-lang=Python", str(directory)],
            capture_output=True, text=True, check=False,
        )  # fmt: skip
        try:
            return {
                "files": len(files),
                "code": json.loads(out.stdout)["Python"]["code"],
                "tool": "cloc",
            }
        except (KeyError, ValueError):
            pass
    return {"files": len(files), "code": sum(code_lines(f) for f in files), "tool": "builtin"}


def complexity(directory: Path) -> dict[str, Any]:
    """McCabe complexity per function and method (radon). Rank C or worse means above 10."""
    try:
        from radon.complexity import cc_visit
        from radon.metrics import mi_visit
    except ImportError:  # pragma: no cover
        return {"available": False}
    scores: list[int] = []
    worst: tuple[int, str] = (0, "")
    maintainability: list[float] = []
    for path in python_files(directory):
        text = path.read_text(encoding="utf-8")
        for block in cc_visit(text):
            scores.append(block.complexity)
            if block.complexity > worst[0]:
                worst = (block.complexity, f"{path.name}:{block.name}")
        maintainability.append(mi_visit(text, multi=True))
    if not scores:
        return {"available": True, "functions": 0}
    return {
        "available": True,
        "functions": len(scores),
        "mean": round(sum(scores) / len(scores), 2),
        "max": worst[0],
        "max_at": worst[1],
        "over_10": sum(1 for s in scores if s > 10),
        "maintainability_index_mean": round(sum(maintainability) / len(maintainability), 1),
    }


def count_tests(patterns: list[str]) -> int:
    total = 0
    for pattern in patterns:
        target = REPO_ROOT / pattern
        files = python_files(target) if target.is_dir() else sorted(REPO_ROOT.glob(pattern))
        for path in files:
            if not path.name.startswith("test_"):
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            total += sum(
                isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name.startswith("test")
                for n in ast.walk(tree)
            )
    return total


# Dependencies ---------------------------------------------------------------------------------


def declared_dependencies(dist_dir: str) -> list[str]:
    pyproject = tomllib.loads(
        (REPO_ROOT / "packages" / dist_dir / "pyproject.toml").read_text(encoding="utf-8")
    )
    return list(pyproject["project"]["dependencies"])


def closure(requirements: list[str], skip: set[str]) -> tuple[set[str], set[str]]:
    """Distribution names reachable from the requirements (markers and extras evaluated), and the
    names that are not installed. `skip` holds workspace packages, which are not dependencies."""
    seen: set[str] = set()
    missing: set[str] = set()
    queue: list[tuple[str, set[str]]] = []
    for text in requirements:
        req = Requirement(text)
        queue.append((canonicalize_name(req.name), set(req.extras)))
    extras_seen: dict[str, set[str]] = {}
    while queue:
        name, extras = queue.pop()
        if name in skip:
            continue
        if name in seen and extras <= extras_seen.get(name, set()):
            continue
        seen.add(name)
        extras_seen.setdefault(name, set()).update(extras)
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            missing.add(name)
            continue
        for text in dist.requires or []:
            req = Requirement(text)
            if req.marker and not any(req.marker.evaluate({"extra": e}) for e in (extras | {""})):
                continue
            queue.append((canonicalize_name(req.name), set(req.extras)))
    return seen, missing


def installed_size(names: set[str]) -> int:
    total = 0
    for name in names:
        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue
        for f in dist.files or []:
            try:
                total += Path(dist.locate_file(f)).stat().st_size
            except OSError:
                continue
    return total


def dependency_footprint(adapter: str) -> dict[str, Any]:
    """Direct requirements, and the transitive distributions that exist only because of this
    adapter (not already needed by the shared agent_core)."""
    spec = ADAPTERS[adapter]
    skip = {canonicalize_name(a["dist"]) for a in ADAPTERS.values()} | {
        canonicalize_name(SHARED["dist"])
    }
    shared, _ = closure(declared_dependencies(SHARED["package"]), skip)
    own_requirements = [
        r
        for r in declared_dependencies(spec["package"])
        if canonicalize_name(Requirement(r).name) not in skip
    ]
    own, missing = closure(own_requirements, skip)
    unique = own - shared
    return {
        "direct": len(own_requirements),
        "transitive_total": len(own),
        "unique_to_adapter": len(unique),
        "unique_installed_mb": round(installed_size(unique) / 1e6, 1),
        "total_installed_mb": round(installed_size(own) / 1e6, 1),
        "not_installed": sorted(missing),
        "largest_unique": sorted(
            ((round(installed_size({n}) / 1e6, 1), n) for n in unique), reverse=True
        )[:5],
    }


def measure() -> dict[str, Any]:
    out: dict[str, Any] = {"shared": _package_footprint(SHARED["package"])}
    for adapter, spec in ADAPTERS.items():
        out[adapter] = _package_footprint(spec["package"]) | {
            "tests": count_tests(spec["tests"]),
            "dependencies": dependency_footprint(adapter),
        }
    return out


def _package_footprint(package: str) -> dict[str, Any]:
    root = REPO_ROOT / "packages" / package / "src" / package
    return {"loc": lines_of_code(root), "complexity": complexity(root)}
