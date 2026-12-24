"""Split the suite between CI jobs that run at the same time.

``pytest --shard 2/6`` collects every test and keeps its own share;
the six shares together are the whole suite, each test exactly once.
A file always stays in one share, so its tests run in the order they
would without the option.

The split is worked out from what pytest collected, so a new test
file needs nothing here. Each share also writes down what it saw
(``--shard-report``), and CI's last job runs
``python -m tests._shards <folder> 6`` to prove no test was left out.
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

# Files whose tests take much longer than most (a rebuilt database,
# about the same for every test, is what a normal test costs). The
# number is how many normal tests the file is worth on top of its
# own. Only the balance depends on it: every file runs either way.
SLOW_FILES = {
    "tests/Modules/Monthly/test_typed_beside_bank.py": 260,
    "tests/Modules/DailyBook/test_cash_count.py": 220,
    "tests/Modules/Monthly/test_own_figures.py": 200,
    "tests/Modules/Batches/test_ach_typed_batch.py": 100,
    "tests/Modules/Auth/test_auth_controllers.py": 55,
}


def parse_shard(value: str) -> tuple[int, int]:
    """``"2/6"`` → ``(2, 6)``."""
    try:
        index, total = (int(part) for part in value.split("/"))
    except ValueError:
        raise ValueError(f"--shard wants N/TOTAL, got {value!r}") from None
    if not 1 <= index <= total:
        raise ValueError(f"--shard {value}: N must be between 1 and TOTAL")
    return index, total


def assign(tests_per_file: dict[str, int], total: int) -> dict[str, int]:
    """Give every file a share, 1 to ``total``: the biggest file
    first, always to the share with the least work so far."""
    weight = {f: n + SLOW_FILES.get(f, 0) for f, n in tests_per_file.items()}
    load = [0] * total
    shares = {}
    for file in sorted(weight, key=lambda f: (-weight[f], f)):
        lightest = load.index(min(load))
        load[lightest] += weight[file]
        shares[file] = lightest + 1
    return shares


def select(files: list[str], index: int, total: int) -> list[bool]:
    """For each collected test (named by its file), whether share
    ``index`` runs it."""
    shares = assign(dict(Counter(files)), total)
    return [shares[file] == index for file in files]


def problems(reports: list[dict], total: int) -> list[str]:
    """What is wrong with the shares' reports; empty when together
    they ran every collected test exactly once."""
    found = []
    seen = sorted(r["index"] for r in reports)
    if seen != list(range(1, total + 1)) or any(r["total"] != total for r in reports):
        found.append(f"expected shares 1 to {total}, got {seen}")
    if not reports:
        return found
    collected = reports[0]["collected"]
    if any(r["collected"] != collected for r in reports):
        found.append("the shares did not collect the same tests")
    ran: Counter[str] = Counter()
    for r in reports:
        ran.update(r["selected"])
    for file in sorted(set(collected) | set(ran)):
        if ran[file] != collected.get(file, 0):
            found.append(f"{file}: collected {collected.get(file, 0)}, ran {ran[file]}")
    return found


def main(argv: list[str]) -> int:
    folder, total = Path(argv[0]), int(argv[1])
    reports = [json.loads(p.read_text()) for p in sorted(folder.rglob("shard-*.json"))]
    found = problems(reports, total)
    for line in found:
        print(line)
    if not found:
        print(f"{sum(reports[0]['collected'].values())} tests, each in one of {total} shares")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
