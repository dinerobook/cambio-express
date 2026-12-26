"""The instruction files Claude Code loads must stay accurate and complete.

The rules are split across the root ``CLAUDE.md`` (always loaded) and
nested ``CLAUDE.md`` files that load when a file in their folder is read.
These checks stop the split from quietly dropping a rule or pointing at
a file that no longer exists.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Folders whose CLAUDE.md files are not this checkout's rules: packages,
# git's own folder, and .claude (it can hold whole other checkouts under
# .claude/worktrees, whose copies made a stale one fail here). The parts
# are counted from the repo root, because a worktree's own path has
# ".claude" in it.
_NOT_OURS = {"node_modules", ".git", ".claude"}

INSTRUCTION_FILES = sorted(
    p
    for p in ROOT.rglob("CLAUDE.md")
    if not _NOT_OURS & set(p.relative_to(ROOT).parts)
)

# Paths inside backticks that start at one of these roots are checked.
_PATH_ROOTS = (
    "api/", "frontend/", "docs/", "tests/", "alembic/", "scripts/",
    "static/", "templates/", "desktop/",
)
_BACKTICK = re.compile(r"`([^`\s]+)`")
# Named on purpose as things that must NOT exist (removed / never committed).
_ABSENT_ON_PURPOSE = {"api/Flask/", "frontend/dist", "app.py"}
# A file named without its folder: `OutboxCollector.cs`, `navConfig.tsx`.
_BARE_FILE = re.compile(
    r"^[A-Za-z0-9_.\-]+\.(?:py|ts|tsx|cs|csproj|css|json|yaml|yml|toml|html|ps1|sh|ini|md|mako|txt|cfg)$"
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
    # A copy inside another checkout is not a rule file of this one.
    assert not [n for n in names if n.startswith(".claude/")], names


def test_every_named_path_exists() -> None:
    missing = [
        f"{p.relative_to(ROOT)}: {named}"
        for p in INSTRUCTION_FILES
        for named in _named_paths(p)
        if not _resolve(named, p)
    ]
    assert not missing, "instruction files name missing paths:\n" + "\n".join(missing)


def _all_files() -> list[Path]:
    """Every file of this checkout, without packages, builds and git."""
    skip = _NOT_OURS | {"dist", "__pycache__", "bin", "obj", ".venv", ".mypy_cache", ".pytest_cache"}
    out = []
    stack = [ROOT]
    while stack:
        for child in stack.pop().iterdir():
            if child.name in skip:
                continue
            if child.is_dir():
                stack.append(child)
            else:
                out.append(child)
    return out


def test_every_file_named_without_its_folder_exists() -> None:
    """`SuperadminBIDrilldown.tsx` stayed in a rule years after the file
    went: a file named without a folder is somewhere in the repo."""
    there = {p.name for p in _all_files()}
    missing = []
    for path in INSTRUCTION_FILES:
        for token in sorted(set(_BACKTICK.findall(_text(path)))):
            token = token.rstrip(".,:;)")
            if _BARE_FILE.match(token) and token not in there | _ABSENT_ON_PURPOSE:
                missing.append(f"{path.relative_to(ROOT).as_posix()}: `{token}`")
    assert not missing, "instruction files name files that are not in the repo:\n" + "\n".join(missing)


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
# list that is not there (five such names sat in the root file). The path
# checks above read paths; this reads code names: a backticked word in
# snake_case or camelCase, or one ending in "()". Each must be a word
# somewhere in the app's own code.

_CODE_DIRS = ("api", "frontend/src", "scripts", "alembic", "static", "desktop", "templates", ".github")
_CODE_SUFFIXES = {
    ".py", ".ts", ".tsx", ".js", ".jsx", ".css", ".cs", ".csproj", ".yaml", ".yml",
    ".toml", ".json", ".html", ".sh", ".ps1", ".mako", ".ini", ".cfg", ".txt",
}
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_CODE_NAME = re.compile(
    r"^_?[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+(?:\(.*\))?$"  # snake_case, CONSTANT_CASE
    r"|^[a-z][A-Za-z0-9]*[a-z][A-Z][A-Za-z0-9]*(?:\(.*\))?$"  # camelCase
    r"|^_?[A-Za-z][A-Za-z0-9_]*\(\)$"                         # anything()
)
# Named in a rule file and rightly not in the app's code: say why.
_NOT_CODE = {
    "subscribe_pr_activity": "a Claude Code tool",
    "outsideWashSales": "a field of the register's file, written as the register writes it",
    "fetchXPage": "a naming pattern (one fetch...Page per list), not one function",
    "create_from_bad_check": "an example name for a link that is not built yet",
}
# Named in a rule file as a thing of the tests: the file it must be in.
_IN_A_TEST = {
    "OWN_KEY": "tests/Core/test_route_auth.py",
    "test_every_superadmin_route_is_gated": "tests/Modules/Staff/test_staff.py",
    "store_grants": "tests/Modules/Staff/test_staff.py",
}


def _words_in(paths: list[Path]) -> set[str]:
    words: set[str] = set()
    for path in paths:
        words.update(_WORD.findall(path.read_text(encoding="utf-8", errors="ignore")))
    return words


def _code_files() -> list[Path]:
    """The app's own code: no tests, no docs, no rule files."""
    out = []
    for path in _all_files():
        rel = path.relative_to(ROOT).as_posix()
        top_level = "/" not in rel
        if path.suffix in _CODE_SUFFIXES and (top_level or rel.startswith(tuple(d + "/" for d in _CODE_DIRS))):
            out.append(path)
    return out


def _code_names(path: Path) -> set[str]:
    names = set()
    for token in re.findall(r"`([^`\n]+)`", _text(path)):
        if _CODE_NAME.match(token):
            name = re.match(r"_?[A-Za-z][A-Za-z0-9_]*", token)
            assert name is not None
            names.add(name.group(0))
    return names


def test_code_names_in_the_rule_files_are_in_the_code() -> None:
    in_code = _words_in(_code_files())
    missing = []
    for path in INSTRUCTION_FILES:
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
