"""Check cashing — is this name on the OFAC list?

Compares a customer (name and date of birth) and the company that wrote
the check with our copy of the sanctions list (``Services/ofac_list.py``)
and keeps the manager's answers. A name that fits stops the check until
a manager has compared the two; nothing decides by itself that someone
IS the person on the list.

Names are compared as sets of words: accents, case, order and small
words ("de", "la", "al") do not count, and one letter wrong in a word of
five or more does not hide it. Most customers here carry common Spanish
names, so a partly matching name is let go when the list's dates of
birth are clearly another person's; the same full name always asks.

Rules: this module's ``INVARIANTS.md`` ("OFAC").
"""
from __future__ import annotations

import hashlib
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Query, Session

from api.Core.Clock import utc_now
from api.Modules.CheckCashing.Models import (
    CheckCompany, CheckCustomer, OfacDecision, OfacEntry, OfacList,
)
from api.Modules.CheckCashing.Services import (
    CheckCashingConflictError, CheckCashingNotFoundError,
)

Party = CheckCustomer | CheckCompany

# A year this far from every one on the list is another person's;
# a "circa" year is less exact.
YEARS_OFF = 2
CIRCA_YEARS_OFF = 5
# A word shorter than this must match to the letter.
FUZZY_FROM = 5

_SMALL_WORDS = frozenset(
    "DE DEL LA LAS LOS Y AL EL BIN IBN BINT JR SR II III IV".split(),
)
_COMPANY_WORDS = frozenset(
    "THE AND OF LLC LLP LP INC INCORPORATED CORP CORPORATION CO COMPANY LTD "
    "LIMITED SA CV RL SRL DE DEL LA LAS LOS Y EL".split(),
)


# ── Words ──────────────────────────────────────────────────


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).upper()
    return re.sub(r"[^A-Z0-9]+", " ", re.sub(r"['’`.]", "", text)).strip()


def _words(text: str, skip: frozenset[str], least: int = 1) -> tuple[str, ...]:
    """The words that count. A name with fewer than ``least`` of them
    keeps its small words ("XU, Bin"), so it can still be found."""
    every = _plain(text).split()
    kept = [w for w in every if w not in skip and len(w) > 1]
    return tuple(dict.fromkeys(kept if len(kept) >= least else every))


def near(a: str, b: str) -> bool:
    """The same word, or one letter added, dropped, changed or swapped
    with its neighbour in a long one."""
    if a == b:
        return True
    if min(len(a), len(b)) < FUZZY_FROM or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    if len(a) != len(b):
        long, short = (a, b) if len(a) > len(b) else (b, a)
        return long[i + 1:] == short[i:]
    return a[i + 1:] == b[i + 1:] or (
        a[i:i + 2] == b[i:i + 2][::-1] and a[i + 2:] == b[i + 2:]
    )


# ── Dates of birth ─────────────────────────────────────────


@dataclass(frozen=True)
class Birth:
    first: int                  # years, both included
    last: int
    day: date | None = None     # when the list gives the whole date
    circa: bool = False


def births(remarks: str) -> list[Birth] | None:
    """Every date of birth in an entry's remarks ("DOB 10 Dec 1948; alt.
    DOB circa 1951; DOB 1960 to 1962"). None when there is none, or one
    we cannot read: then a date never rules the entry out."""
    found: list[Birth] = []
    for text in re.findall(r"\bDOB ([^;)]+)", remarks):
        text = text.strip().rstrip(".").strip()
        years = [int(y) for y in re.findall(r"\b(?:1[89]|20)\d\d\b", text)]
        if not years:
            return None
        day = None
        if len(years) == 1:
            try:
                day = datetime.strptime(text, "%d %b %Y").date()
            except ValueError:
                day = None
        found.append(Birth(
            min(years), max(years), day, circa="circa" in text.lower(),
        ))
    return found or None


def same_birth(dob: date | None, listed: list[Birth] | None) -> bool | None:
    """True: a date on the list fits exactly. False: every one is
    clearly somebody else's. None: we cannot tell."""
    if dob is None or not listed:
        return None
    for b in listed:
        if b.day == dob or (b.day is None and b.first <= dob.year <= b.last):
            return True
    for b in listed:
        off = CIRCA_YEARS_OFF if b.circa else YEARS_OFF
        if b.first - off <= dob.year <= b.last + off:
            return None
    return False


# ── The list in memory ─────────────────────────────────────


@dataclass(frozen=True)
class Name:
    uid: int
    person: bool
    words: tuple[str, ...]
    # A person's family names (the part before the comma).
    family: frozenset[str]


class Index:
    """The list's names by word, built once per copy and process."""

    def __init__(self, rows: list[tuple[int, str, str, str]]) -> None:
        self.names: list[Name] = []
        self.by_word: dict[str, list[int]] = {}
        self.joined: dict[str, list[int]] = {}
        for uid, kind, name, aliases in rows:
            person = kind == "individual"
            for text in [name, *filter(None, aliases.split("\n"))]:
                self._add(uid, person, text)
        self.by_length: dict[int, list[str]] = {}
        for word in self.by_word:
            self.by_length.setdefault(len(word), []).append(word)
        # The same few words come back with every look at a check.
        self.like = lru_cache(maxsize=4096)(self._like)

    def _add(self, uid: int, person: bool, text: str) -> None:
        skip = _SMALL_WORDS if person else _COMPANY_WORDS
        words = _words(text, skip, 2 if person else 1)
        if not words:
            return
        family, comma, given = text.partition(",")
        at = len(self.names)
        self.names.append(Name(
            uid, person, words,
            # None left of a one-letter family name ("O, Yong Ho").
            frozenset(_words(family, skip)) & frozenset(words)
            if person and comma else frozenset(),
        ))
        for word in words:
            self.by_word.setdefault(word, []).append(at)
        if person and comma:
            # "ABD AL-RAHMAN" and "ABDULRAHMAN", written as one.
            whole = "".join(_words(given, skip) + _words(family, skip))
            self.joined.setdefault(whole, []).append(at)

    def _like(self, word: str) -> tuple[str, ...]:
        if len(word) < FUZZY_FROM:
            return (word,) if word in self.by_word else ()
        return tuple(
            other for n in (len(word) - 1, len(word), len(word) + 1)
            for other in self.by_length.get(n, ()) if near(word, other)
        )

    def shared(self, words: tuple[str, ...]) -> dict[int, list[tuple[str, str]]]:
        """Names with a word in common: position → (ours, theirs)."""
        out: dict[int, list[tuple[str, str]]] = {}
        for word in words:
            for other in self.like(word):
                for at in self.by_word[other]:
                    out.setdefault(at, []).append((word, other))
        return out


@dataclass
class Fit:
    same_name: bool = False


def person_fits(
    index: Index, name: str, dob: date | None,
    listed: Any,
) -> dict[int, Fit]:
    """List entries a person's name fits: uid → how. ``listed(uid)``
    gives the entry's dates of birth."""
    words = _words(name, _SMALL_WORDS, 2)
    fits: dict[int, Fit] = {}

    def keep(uid: int, same_name: bool) -> None:
        fit = fits.setdefault(uid, Fit())
        fit.same_name = fit.same_name or same_name

    for at in index.joined.get("".join(words), ()):
        keep(index.names[at].uid, True)
    for at, pairs in index.shared(words).items():
        entry = index.names[at]
        if not entry.person:
            continue
        ours = {a for a, _ in pairs}
        theirs = {b for _, b in pairs}
        all_ours = len(ours) == len(words)
        all_theirs = len(theirs) == len(entry.words)
        if len(entry.words) == 1:
            # "AUNG, Aung", or a nickname: nothing less than all of it.
            if not all_ours:
                continue
        elif entry.family:
            # A family name and a given name, at least.
            if not (theirs & entry.family and theirs - entry.family):
                continue
        elif len(theirs) < 2:
            continue
        if all_ours and all_theirs:
            keep(entry.uid, True)
            continue
        birth = same_birth(dob, listed(entry.uid))
        # The whole of the shorter name is in the longer one, and the
        # date of birth does not speak against it; or the date fits.
        if birth or ((all_ours or all_theirs) and birth is None):
            keep(entry.uid, False)
    return fits


def company_fits(index: Index, name: str) -> dict[int, Fit]:
    """List entries a company's name fits. A person's check carries a
    person's name, so people count too, on the whole name only: there
    is no date of birth to tell two of them apart."""
    fits: dict[int, Fit] = {}
    for skip, person in ((_COMPANY_WORDS, False), (_SMALL_WORDS, True)):
        words = _words(name, skip, 2 if person else 1)
        for at, pairs in index.shared(words).items():
            entry = index.names[at]
            if entry.person != person:
                continue
            ours = {a for a, _ in pairs}
            theirs = {b for _, b in pairs}
            all_ours = len(ours) == len(words)
            all_theirs = len(theirs) == len(entry.words)
            same = all_ours and all_theirs and (not person or len(words) > 1)
            inside = not person and (
                (all_ours and len(words) >= 3)
                or (all_theirs and len(entry.words) >= 3)
            )
            if same or inside:
                fit = fits.setdefault(entry.uid, Fit())
                fit.same_name = fit.same_name or same
    return fits


_lock = threading.Lock()
_held: tuple[str, Index] | None = None


def _digest(db: Session) -> str:
    row = db.query(OfacList.digest).filter(OfacList.id == 1).first()
    return str(row[0]) if row else ""


def get_index(db: Session) -> Index | None:
    """The index of the copy in the database; None before the first."""
    global _held
    digest = _digest(db)
    if not digest:
        return None
    held = _held
    if held is not None and held[0] == digest:
        return held[1]
    with _lock:
        if _held is not None and _held[0] == digest:
            return _held[1]
        rows = [
            (int(uid), str(kind), str(name), str(aliases or ""))
            for uid, kind, name, aliases in db.query(
                OfacEntry.uid, OfacEntry.kind, OfacEntry.name, OfacEntry.aliases,
            ).order_by(OfacEntry.uid)
        ]
        index = Index(rows)
        # A refresh may have landed between the two reads.
        if _digest(db) == digest:
            _held = (digest, index)
        return index


# ── Hits and answers ───────────────────────────────────────


@dataclass
class Hit:
    entry: OfacEntry
    same_name: bool
    # not_same, same, or None while nobody has answered.
    decision: OfacDecision | None = None


@dataclass
class Screen:
    """One party against the list."""
    open: list[Hit] = field(default_factory=list)
    # A manager said this IS the one on the list.
    confirmed: list[Hit] = field(default_factory=list)


def entry_hash(entry: OfacEntry) -> str:
    text = "\0".join((
        entry.name, entry.aliases or "", entry.programs or "", entry.remarks or "",
    ))
    return hashlib.sha256(text.encode()).hexdigest()


def _name(party: Party) -> str:
    return str(party.full_name if isinstance(party, CheckCustomer) else party.name)


def _dob(party: Party) -> date | None:
    return party.dob if isinstance(party, CheckCustomer) else None


def _party_filter(party: Party) -> dict[str, int]:
    key = "customer_id" if isinstance(party, CheckCustomer) else "company_id"
    return {key: int(party.id)}


def latest_decisions(db: Session, party: Party) -> dict[int, OfacDecision]:
    """The answer that counts for each list entry."""
    rows = (
        db.query(OfacDecision).filter_by(**_party_filter(party))
        .order_by(OfacDecision.id)
    )
    return {int(r.entry_uid): r for r in rows}


def _still_holds(decision: OfacDecision, party: Party, entry: OfacEntry) -> bool:
    """"Not the same person" was said of this name, this date of birth
    and this entry; any of them changing asks again. "The same" stays
    until a manager says otherwise."""
    return decision.decision == "same" or (
        decision.party_name == _name(party)
        and decision.party_dob == _dob(party)
        and decision.entry_hash == entry_hash(entry)
    )


def screen(db: Session, party: Party) -> Screen:
    """What a party's name brings up, answered or not."""
    result = Screen()
    index = get_index(db)
    if index is None:
        return result
    decisions = latest_decisions(db, party)
    if isinstance(party, CheckCustomer):
        def listed(uid: int) -> list[Birth] | None:
            entry = db.get(OfacEntry, uid)
            return births(entry.remarks or "") if entry is not None else None
        fits = person_fits(index, _name(party), _dob(party), listed)
    else:
        fits = company_fits(index, _name(party))
    for uid, answer in decisions.items():
        if answer.decision == "same":
            fits.setdefault(uid, Fit())
    for uid, fit in fits.items():
        entry = db.get(OfacEntry, uid)
        if entry is None:       # it left the list
            continue
        decision = decisions.get(uid)
        if decision is not None and not _still_holds(decision, party, entry):
            decision = None
        hit = Hit(entry, fit.same_name, decision)
        if decision is None:
            result.open.append(hit)
        elif decision.decision == "same":
            result.confirmed.append(hit)
    result.open.sort(key=lambda h: (not h.same_name, h.entry.name))
    return result


def decide(
    db: Session, party: Party, *, entry_uid: int, decision: str, note: str,
    user_id: int,
) -> OfacDecision:
    """Save a manager's answer about one entry the party's name brings
    up, or change the one before."""
    found = screen(db, party)
    hit = next(
        (h for h in found.open + found.confirmed if int(h.entry.uid) == entry_uid),
        None,
    )
    entry = hit.entry if hit is not None else None
    if entry is None and entry_uid in latest_decisions(db, party):
        entry = db.get(OfacEntry, entry_uid)
    if entry is None:
        raise CheckCashingNotFoundError("This name is not on the list any more.")
    if not note.strip():
        raise CheckCashingConflictError("Say what you compared.")
    row = OfacDecision(
        store_id=party.store_id, entry_uid=entry.uid, entry_name=entry.name,
        entry_hash=entry_hash(entry), party_name=_name(party),
        party_dob=_dob(party), decision=decision, note=note.strip(),
        decided_by=user_id, decided_at=utc_now(), **_party_filter(party),
    )
    db.add(row)
    db.flush()
    return row


def decisions_query(
    db: Session, store_ids: list[int], q: str = "",
) -> Query[OfacDecision]:
    """Every answer of the owner's stores, newest first."""
    query = db.query(OfacDecision).filter(OfacDecision.store_id.in_(store_ids))
    text = q.strip()
    if len(text) >= 2:
        like = f"%{text}%"
        query = query.filter(
            OfacDecision.party_name.ilike(like) | OfacDecision.entry_name.ilike(like),
        )
    return query.order_by(OfacDecision.id.desc())


def latest_ids(db: Session, rows: list[OfacDecision]) -> set[int]:
    """Which of these answers are the ones that count."""
    if not rows:
        return set()
    found = (
        db.query(func.max(OfacDecision.id))
        .filter(OfacDecision.entry_uid.in_({r.entry_uid for r in rows}))
        .group_by(
            OfacDecision.customer_id, OfacDecision.company_id,
            OfacDecision.entry_uid,
        )
    )
    return {int(i) for (i,) in found}


def drop_decisions(db: Session, party: Party) -> None:
    """Before a party is deleted. One a manager said IS on the list
    stays: it is the record the law asks for."""
    if any(d.decision == "same" for d in latest_decisions(db, party).values()):
        raise CheckCashingConflictError(
            "A manager confirmed this name is on the OFAC list, so the "
            "record must be kept. Block it instead.",
        )
    db.query(OfacDecision).filter_by(**_party_filter(party)).delete(
        synchronize_session=False,
    )


def rehome_decisions(db: Session, store_id: int, user_ids: list[int]) -> None:
    """Before a store is purged: answers follow a customer or company
    that moved to a sibling store (``rehome_shared_parties``), and a
    sibling's answer loses the pointer at a deleted login."""
    for decision in db.query(OfacDecision).filter_by(store_id=store_id):
        party: Party | None = (
            db.get(CheckCustomer, decision.customer_id) if decision.customer_id
            else db.get(CheckCompany, decision.company_id)
        )
        if party is not None and party.store_id != store_id:
            decision.store_id = party.store_id
    db.flush()
    if user_ids:
        db.query(OfacDecision).filter(
            OfacDecision.store_id != store_id,
            OfacDecision.decided_by.in_(user_ids),
        ).update({"decided_by": None}, synchronize_session=False)
