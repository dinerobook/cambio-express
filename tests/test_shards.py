"""``pytest --shard N/TOTAL`` (tests/_shards.py): the shares together
are the whole suite, and CI notices when they are not."""
import json
from collections import Counter
from pathlib import Path

import pytest

from tests._shards import SLOW_FILES, assign, main, parse_shard, problems, select

_ROOT = Path(__file__).resolve().parents[1]
_FILES = ["a.py"] * 5 + ["b.py"] * 3 + ["c.py"] * 3 + ["d.py"]


def _reports(files=_FILES, total=3):
    out = []
    for index in range(1, total + 1):
        keep = select(files, index, total)
        out.append({
            "index": index, "total": total, "collected": dict(Counter(files)),
            "selected": dict(Counter(f for f, mine in zip(files, keep) if mine)),
        })
    return out


@pytest.mark.parametrize("total", [1, 2, 3, 6])
def test_every_test_runs_in_exactly_one_share(total):
    shares = [select(_FILES, i, total) for i in range(1, total + 1)]
    assert [sum(mine) for mine in zip(*shares)] == [1] * len(_FILES)


def test_a_file_is_never_split():
    assert set(assign({"a.py": 5, "b.py": 3}, 2).values()) == {1, 2}
    for index in (1, 2, 3):
        keep = select(_FILES, index, 3)
        by_file = {f: {k for g, k in zip(_FILES, keep) if g == f} for f in _FILES}
        assert all(len(kept) == 1 for kept in by_file.values())


def test_the_work_is_balanced():
    shares = assign({f"f{i}.py": 10 for i in range(12)}, 6)
    assert Counter(shares.values()) == {n: 2 for n in range(1, 7)}


def test_a_slow_file_counts_for_more_than_its_tests():
    slow = next(iter(SLOW_FILES))
    shares = assign({slow: 1, "a.py": 50, "b.py": 50}, 2)
    assert shares["a.py"] == shares["b.py"] != shares[slow]


def test_slow_files_exist():
    assert [f for f in SLOW_FILES if not (_ROOT / f).is_file()] == []


@pytest.mark.parametrize("value, parsed", [("1/1", (1, 1)), ("2/6", (2, 6))])
def test_shard_option_is_read(value, parsed):
    assert parse_shard(value) == parsed


@pytest.mark.parametrize("value", ["0/6", "7/6", "2", "a/b", "1/2/3", ""])
def test_a_wrong_shard_option_is_refused(value):
    with pytest.raises(ValueError):
        parse_shard(value)


def test_complete_reports_have_no_problems():
    assert problems(_reports(), 3) == []


def test_a_missing_share_is_a_problem():
    found = problems(_reports()[:2], 3)
    assert "expected shares 1 to 3, got [1, 2]" in found
    assert any("collected" in line for line in found[1:])


def test_no_reports_is_a_problem():
    assert problems([], 3) == ["expected shares 1 to 3, got []"]


def test_shares_that_collected_different_tests_are_a_problem():
    reports = _reports()
    reports[1]["collected"]["new.py"] = 1
    assert "the shares did not collect the same tests" in problems(reports, 3)


@pytest.mark.parametrize("change", [-1, 1])
def test_a_test_left_out_or_run_twice_is_a_problem(change):
    reports = _reports()
    file = next(iter(reports[0]["selected"]))
    reports[0]["selected"][file] += change
    assert len(problems(reports, 3)) == 1


def test_the_ci_command_passes_and_fails(tmp_path, capsys):
    reports = _reports()
    for r in reports:
        (tmp_path / f"shard-{r['index']}.json").write_text(json.dumps(r))
    assert main([str(tmp_path), "3"]) == 0
    assert "12 tests" in capsys.readouterr().out
    (tmp_path / "shard-2.json").unlink()
    assert main([str(tmp_path), "3"]) == 1
