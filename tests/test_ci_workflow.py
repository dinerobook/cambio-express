"""CI must run every check CLAUDE.md asks of a commit.

Until Dec 2026 the SPA's Vitest suite ran only on a developer's
computer, so a screen could break on main with CI green (#1137). This
fails if a CI edit drops any of the checks again. Read as text: the
workflow file is plain YAML and PyYAML is not an app dependency.
"""
import re
from pathlib import Path

_CI = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"


def _text() -> str:
    return _CI.read_text(encoding="utf-8")


def _job(name: str) -> str:
    """The lines of one top-level job, up to the next job."""
    m = re.search(rf"^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)",
                  _text(), flags=re.S | re.M)
    assert m, f"no CI job {name!r}"
    return m.group(1)


def test_ci_runs_the_api_tests_and_mypy():
    assert "-m pytest" in _job("build")
    assert "run: python -m mypy" in _job("build")


def test_ci_runs_the_spa_lint_and_build():
    assert "run: npm run lint -- --max-warnings 0" in _job("build")
    assert "run: npm run build" in _job("build")


def test_ci_runs_every_spa_test_shard():
    job = _job("spa-tests")
    assert "shard: [1, 2, 3, 4]" in job
    assert "fail-fast: false" in job
    assert "npm ci" in job
    assert "run: npx vitest run --shard=${{ matrix.shard }}/4" in job
