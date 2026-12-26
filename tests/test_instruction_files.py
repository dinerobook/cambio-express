"""The instruction files Claude Code loads must stay accurate and complete.

The rules are split across the root ``CLAUDE.md`` (always loaded) and
nested ``CLAUDE.md`` files that load when a file in their folder is read.
These checks stop the split from quietly dropping a rule or pointing at
a file that no longer exists.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Folders whose CLAUDE.md files are not this checkout's rules: packages,
# git's own folder, and .claude (it can hold whole other checkouts under
# .claude/worktrees, whose copies made a stale one fail here). The parts
# are counted from the repo root, because a worktree's own path has
# ".claude" in it.
_NOT_OURS = {"node_modules", ".git", ".claude"}
_BUILT = {"dist", "__pycache__", "bin", "obj", ".venv", "venv", ".mypy_cache", ".pytest_cache", "htmlcov"}


def _is_ours(rel: str) -> bool:
    return not _NOT_OURS & set(rel.split("/"))


def _repo_files() -> list[str]:
    """Every file git tracks or would add, as paths from the repo root.

    Asking git keeps ignored files out (a build, a private note or a
    list of logins is never opened) and does not walk into packages or
    other checkouts: walking them took 18 seconds in a checkout that
    holds worktrees. Without git the folders are walked and pruned."""
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard", "-z"],
            cwd=ROOT, capture_output=True, check=True,
        ).stdout.decode("utf-8").split("\0")
    except (OSError, subprocess.CalledProcessError):
        listed = []
        for folder, dirs, files in os.walk(ROOT):
            dirs[:] = [d for d in dirs if d not in _NOT_OURS | _BUILT]
            listed.extend((Path(folder) / f).relative_to(ROOT).as_posix() for f in files)
    return sorted(n for n in listed if n and (ROOT / n).is_file())


REPO_FILES = _repo_files()

INSTRUCTION_FILES = [
    ROOT / n for n in REPO_FILES if n.rsplit("/", 1)[-1] == "CLAUDE.md" and _is_ours(n)
]
# The names in the two documents every rule file sends its reader to are
# checked like a rule file's. Not read yet: the six `INVARIANTS.md`
# files (25 names in them fail these checks today).
RULE_DOCS = [*INSTRUCTION_FILES, ROOT / "README.md", ROOT / "docs" / "design-system" / "UI-STANDARDS.md"]

# Paths inside backticks that start at one of these roots are checked.
_PATH_ROOTS = (
    "api/", "frontend/", "docs/", "tests/", "alembic/", "scripts/",
    "static/", "templates/", "desktop/",
)
_BACKTICK = re.compile(r"`([^`\s]+)`")
# Named on purpose as things that must NOT exist (removed / never committed).
_ABSENT_ON_PURPOSE = {"api/Flask/", "frontend/dist", "app.py"}
# The README's "start here" rows name files a reader is about to make.
_EXAMPLE_FILES = {
    "NewPage.module.css", "frontend/src/routes/NewPage.tsx",
    "api/Modules/X/Services/foo.py", "tests/Modules/X/test_foo.py",
}
_FILE_ENDING = r"\.(?:py|ts|tsx|cs|csproj|css|json|yaml|yml|toml|html|ps1|sh|ini|md|mako|txt|cfg|svg)$"
# A file named without its folder: `OutboxCollector.cs`, `navConfig.tsx`.
_BARE_FILE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.\-]*" + _FILE_ENDING)
# A file named by a path: `Services/naxml.py`, `api/Core/Audit.py`.
_FILE_PATH = re.compile(r"^[A-Za-z0-9_.\-/]+/[A-Za-z0-9_.\-]+" + _FILE_ENDING)
# A short path is read from the rule file's own folder, or from one of these.
_SHORT_PATH_BASES = (
    "", "api/", "api/Modules/", "frontend/", "frontend/src/", "frontend/src/components/",
    "desktop/windows/", "docs/design-system/", "tests/",
)


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _named_paths(path: Path) -> list[str]:
    out = []
    for token in _BACKTICK.findall(_text(path)):
        token = token.rstrip(".,:;)")
        if any(ch in token for ch in "<>{}*"):
            continue
        if token.startswith(_PATH_ROOTS) and token not in _ABSENT_ON_PURPOSE:
            out.append(token)
    return out


def _resolve(named: str, source: Path) -> bool:
    """A path resolves from the repo root, or from the file's own folder
    (``frontend/CLAUDE.md`` says ``src/...``)."""
    return (ROOT / named).exists() or (source.parent / named).exists()


def test_instruction_files_found() -> None:
    names = {p.relative_to(ROOT).as_posix() for p in INSTRUCTION_FILES}
    for expected in (
        "CLAUDE.md",
        "api/CLAUDE.md",
        "frontend/CLAUDE.md",
        "alembic/CLAUDE.md",
        "desktop/windows/CLAUDE.md",
    ):
        assert expected in names
    # A copy inside another checkout, or inside a package, is not a rule
    # file of this one (the old walk read 1,099 such copies).
    assert not _is_ours(".claude/worktrees/x/api/CLAUDE.md")
    assert not _is_ours("frontend/node_modules/x/CLAUDE.md")
    assert _is_ours("api/Modules/Fuel/CLAUDE.md")


def test_every_named_path_exists() -> None:
    missing = [
        f"{p.relative_to(ROOT)}: {named}"
        for p in INSTRUCTION_FILES
        for named in _named_paths(p)
        if not _resolve(named, p)
    ]
    assert not missing, "instruction files name missing paths:\n" + "\n".join(missing)


def _code_spans(text: str) -> list[str]:
    """The inline code of a document, also a span that runs over a line
    end (a third of the long names do). Fenced blocks are left out. A
    span never leaves its paragraph, list item or table row, so one
    stray backtick cannot shift the pairing of everything after it."""
    spans: list[str] = []
    block: list[str] = []
    fenced = False

    def flush() -> None:
        if block:
            spans.extend(re.sub(r"\s+", " ", s).strip() for s in re.findall(r"`([^`]+)`", " ".join(block)))
            block.clear()

    for line in text.split("\n"):
        line = re.sub(r"^\s*(?:>\s?)?", "", line).rstrip()
        if line.startswith("```"):
            fenced = not fenced
            flush()
        elif not fenced:
            if not line or re.match(r"(?:[-*] |\d+\. |\||#)", line):
                flush()
            if line:
                block.append(line)
    flush()
    return spans


def test_every_file_a_rule_names_exists() -> None:
    """`SuperadminBIDrilldown.tsx` stayed in the README long after the
    file went. A file named alone is somewhere in the repo; one named by
    a short path is found from the document's folder or a usual base."""
    there = set(REPO_FILES)
    names_there = {n.rsplit("/", 1)[-1] for n in REPO_FILES}
    missing = []
    for path in RULE_DOCS:
        rel = path.relative_to(ROOT).as_posix()
        folder = rel.rsplit("/", 1)[0] + "/" if "/" in rel else ""
        for span in sorted(set(_code_spans(_text(path)))):
            token = span.rstrip(".,:;)")
            if token in _ABSENT_ON_PURPOSE | _EXAMPLE_FILES:
                continue
            if _BARE_FILE.match(token):
                found = token in names_there
            elif _FILE_PATH.match(token):
                found = any(base + token in there for base in (folder, *_SHORT_PATH_BASES))
            else:
                continue
            if not found:
                missing.append(f"{rel}: `{token}`")
    assert not missing, "these files are named and are not in the repo:\n" + "\n".join(missing)


def test_frontend_relative_paths_exist() -> None:
    src = ROOT / "frontend"
    missing = [
        token
        for token in _BACKTICK.findall(_text(src / "CLAUDE.md"))
        if token.startswith("src/") and not any(c in token for c in "<>{}*")
        and not (src / token.rstrip(".,:;)")).exists()
    ]
    assert not missing, missing


def test_every_invariants_file_is_imported_by_its_module() -> None:
    for inv in sorted((ROOT / "api" / "Modules").glob("*/INVARIANTS.md")):
        claude = inv.parent / "CLAUDE.md"
        assert claude.exists(), f"{inv.parent.name} has INVARIANTS.md but no CLAUDE.md"
        assert "@INVARIANTS.md" in _text(claude), (
            f"{claude.relative_to(ROOT)} must import @INVARIANTS.md"
        )


def test_no_instruction_file_in_the_design_export() -> None:
    # The claude.ai/design export carried a Flask-era CLAUDE.md that
    # auto-loaded stale rules whenever a kit file was read.
    stale = list((ROOT / "docs" / "design-system" / "project").rglob("CLAUDE.md"))
    assert not stale, stale


# Code and test comments cite "invariant N", so a number is never used
# twice, skipped or moved. A new invariant takes the next number and
# raises this with it.
INVARIANT_COUNT = 26


def _invariant_numbers(root: str) -> list[int]:
    """The numbers of the list under "Critical invariants", in file order."""
    head = "\n## Critical invariants"
    assert head in root, 'the root CLAUDE.md lost its "## Critical invariants" heading'
    section = root.split(head, 1)[1].split("\n## ", 1)[0]
    return [int(n) for n in re.findall(r"^(\d+)\. ", section, re.M)]


def test_root_lists_every_invariant_and_stays_short() -> None:
    root = _text(ROOT / "CLAUDE.md")
    numbers = _invariant_numbers(root)
    # Two rules shared the number 25 for a while: this walked 1 to 24 only.
    twice = sorted({n for n in numbers if numbers.count(n) > 1})
    assert not twice, f"invariant number used twice: {twice}"
    assert numbers == list(range(1, INVARIANT_COUNT + 1)), (
        f"the invariants must be 1 to {INVARIANT_COUNT} in order, none skipped; got {numbers}"
    )
    assert len(root.encode("utf-8")) < 20_000, "root CLAUDE.md is loaded every session; keep it short"


# One token per rule the old single CLAUDE.md carried. Each must survive
# somewhere in the instruction files.
KEY_RULES = (
    "allow_promotion_codes=True",
    "db.get(Model, id)",
    "WRITE_EXEMPT_PREFIXES",
    "STORE_OWNED_MODELS",
    "audit_superadmin",
    "Customers.Services.upsert",
    "store_feature_enabled",
    "total_collected = send_amount",
    "sha256",
    "needs_totp",
    "useUrlFilterState",
    "client_ip",
    "enqueue",
    "SameSite=Lax",
    "ranks.py",
    "authorize_store_id",
    "PUBLIC",
    "allow_inf_nan",
    "with_page_security_headers",
    "MODULE_PREFIX",
    "useUnsavedGuard",
    "access.ts",
    "PageCrumbs",
    "#3fff00",
    "Space Grotesk",
    "RowActions",
    "react-hook-form",
    "generate-types",
    "cashnet",
    "COVERED_FILES",
    "BUILTIN_BANK_RULES",
    "WEBAUTHN_RP_ID",
    "save_policy()",
    "BellKind",
    "opt_in_flag_enabled",
)


def test_key_rules_survive() -> None:
    corpus = "\n".join(_text(p) for p in INSTRUCTION_FILES)
    missing = [rule for rule in KEY_RULES if rule not in corpus]
    assert not missing, f"rules dropped from the instruction files: {missing}"


# --- Code names the rule files tell a reader to use are in the code --------
#
# A rule that names `_TRIAL_EXEMPT` sends the next session looking for a
# list that is not there. The path checks above read paths; this reads
# the code names in the inline code of a rule file: snake_case,
# camelCase and PascalCase words, calls, `<Components>` and dotted names
# (`Customers.Services.upsert()`, every part of it). Each must be a word
# somewhere in the app's own code.
#
# What it cannot see: a name that is gone but still stands in a comment
# or an old migration (`_STORE_OWNED_MODELS` did). Reading finds those.

_CODE_DIRS = ("api/", "frontend/src/", "scripts/", "alembic/", "static/", "desktop/", "templates/", ".github/")
_CODE_SUFFIXES = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".cs", ".csproj", ".yaml", ".yml",
    ".toml", ".json", ".html", ".sh", ".ps1", ".mako", ".ini", ".cfg", ".txt",
}
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CODE_NAME = re.compile(
    r"^_?[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+(?:\(.*\))?$"  # snake_case, CONSTANT_CASE
    r"|^[a-z][A-Za-z0-9]*[a-z][A-Z][A-Za-z0-9]*(?:\(.*\))?$"  # camelCase
    r"|^[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)+$"                    # PascalCase
    r"|^_?[A-Za-z][A-Za-z0-9_]*\(\)$"                         # anything()
)
_COMPONENT = re.compile(r"^<([A-Z][A-Za-z0-9]*)[ >/]")
_DOTTED = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+(?:\(.*\))?$")
# Named in a rule file and rightly not in the app's code: say why.
_NOT_CODE = {
    "subscribe_pr_activity": "a Claude Code tool",
    "outsideWashSales": "a field of the register's file, written as the register writes it",
    "fetchXPage": "a naming pattern (one fetch...Page per list), not one function",
    "create_from_bad_check": "an example name for a link that is not built yet",
    "DetailRow": "UI-STANDARDS names it as what not to build",
    "StatRow": "UI-STANDARDS names it as what not to build",
    "UnreadBadge": "UI-STANDARDS names it as what not to build",
}
# Not in the app's code, but in the test that pins it: the file it must be in.
_IN_A_TEST = {
    "OWN_KEY": "tests/Core/test_route_auth.py",
    "test_every_superadmin_route_is_gated": "tests/Modules/Staff/test_staff.py",
    "store_grants": "tests/Modules/Staff/test_staff.py",
    "test_every_report_card_label_is_sentence_case": "tests/Modules/Reports/test_reports_controllers.py",
}


def _words_in(paths: list[Path]) -> set[str]:
    words: set[str] = set()
    for path in paths:
        words.update(_WORD.findall(path.read_text(encoding="utf-8", errors="ignore")))
    return words


def _code_files() -> list[Path]:
    """The app's own code: no tests, no docs, no rule files."""
    return [
        ROOT / n
        for n in REPO_FILES
        if Path(n).suffix in _CODE_SUFFIXES and ("/" not in n or n.startswith(_CODE_DIRS))
    ]


def _code_names(path: Path) -> set[str]:
    """Each code name a document gives; a dotted name gives all its parts."""
    names: set[str] = set()
    for span in _code_spans(_text(path)):
        component = _COMPONENT.match(span)
        if component:
            names.add(component.group(1))
        elif _CODE_NAME.match(span):
            names.add(_WORD.findall(span)[0])
        elif _DOTTED.match(span) and not _BARE_FILE.match(span.rstrip(".,:;)")):
            names.update(re.sub(r"\(.*\)$", "", span).split("."))
    return names


def test_code_names_in_the_rule_files_are_in_the_code() -> None:
    in_code = _words_in(_code_files())
    missing = []
    for path in RULE_DOCS:
        for name in sorted(_code_names(path)):
            if name in in_code or name in _NOT_CODE:
                continue
            test_file = _IN_A_TEST.get(name)
            if test_file and name in _words_in([ROOT / test_file]):
                continue
            missing.append(f"{path.relative_to(ROOT).as_posix()}: `{name}`")
    assert not missing, (
        "A rule file names code that is not in the code. Correct the name, or "
        "list it in _NOT_CODE with the reason:\n  " + "\n  ".join(missing)
    )
    stale = sorted(name for name in [*_NOT_CODE, *_IN_A_TEST] if name in in_code)
    assert not stale, f"in the code now, take them off the exception lists: {stale}"
