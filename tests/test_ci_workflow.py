"""CI must run every check CLAUDE.md asks of a commit, and main must
refuse a merge when any of them fails.

Until Dec 2026 the SPA's Vitest suite ran only on a developer's
computer, so a screen could break on main with CI green (#1137), and
the browser tests were allowed to fail, so nobody saw that all of
them did. This fails if a CI edit drops any of the checks again. Read
as text: the workflow file is plain YAML and PyYAML is not an app
dependency.
"""
import re
from pathlib import Path

_CI = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"


def _text() -> str:
    return _CI.read_text(encoding="utf-8")


def _jobs() -> dict[str, str]:
    """Every job's lines, by its id."""
    body = _text().split("\njobs:\n", 1)[1]
    parts = re.split(r"^  ([\w-]+):\n", body, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2]))


def _job(name: str) -> str:
    assert name in _jobs(), f"no CI job {name!r}"
    return _jobs()[name]


def test_ci_checks_types_lint_and_build():
    job = _job("checks")
    assert "run: python -m compileall -q ." in job
    assert "import asgi" in job
    assert "run: python -m mypy" in job
    assert "run: npm run lint -- --max-warnings 0" in job
    assert "run: npm run build" in job


def test_ci_runs_every_share_of_the_api_tests():
    job = _job("api-tests")
    assert "shard: [1, 2, 3, 4, 5, 6]" in job
    assert "fail-fast: false" in job
    assert "coverage run --source=api -m pytest" in job
    assert "--shard=${{ matrix.shard }}/6" in job
    # Only the browser tests are left out here; they have their own job.
    assert re.findall(r"--ignore=\S+|--deselect\S*| -k ", job) == ["--ignore=tests/smoke"]


def test_ci_runs_the_browser_tests():
    job = _job("browser-tests")
    assert "run: playwright install --with-deps chromium" in job
    assert "run: pytest tests/smoke/" in job


def test_ci_runs_every_spa_test_shard():
    job = _job("spa-tests")
    assert "shard: [1, 2, 3, 4]" in job
    assert "fail-fast: false" in job
    assert "npm ci" in job
    assert "run: npx vitest run --shard=${{ matrix.shard }}/4" in job


def test_no_check_is_allowed_to_fail():
    assert "continue-on-error" not in _text()


def test_the_required_check_waits_for_every_job():
    """Main's branch protection asks for "Syntax + Import + Tests" by
    name, so that name must belong to the job that needs all others.
    ``if: always()`` matters: a skipped required check counts as
    passed."""
    gate = _job("build")
    assert "name: Syntax + Import + Tests\n" in gate
    assert "\n    if: always()\n" in gate
    needs = re.search(r"needs: \[(.*?)\]", gate)
    assert needs
    assert set(needs[1].split(", ")) == set(_jobs()) - {"build"}
    assert '[ "$result" = success ] || exit 1' in gate


def test_the_required_check_adds_the_shares_up():
    gate = _job("build")
    assert "run: python -m tests._shards ci-report 6" in gate
    assert "coverage combine ci-report/coverage-*" in gate
    assert "coverage report --fail-under=80" in gate


def test_ci_runs_on_every_pull_request_and_on_main():
    triggers = _text().split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert "push:\n    branches: [main]" in triggers
    assert 'pull_request:\n    branches: ["**"]' in triggers
    assert "paths" not in triggers
