"""How a name is written on the Daily book and for a department: every
word starts with a capital (owner, 2026-12-31: "daily book ho ya
department us k ander har word ka phela character capital rakho").

``capital_words`` is the one place that does it. The name of a
department, of a Daily book field, of a way of paying or of an expense
goes through it wherever it is saved, so "LOTTO PAID IN" from a
register's file, "lotto paid in" typed by a person and "Lotto Paid In"
are one name that looks one way.

* A name all in capitals is the register's way of writing: its words
  get small letters after the first. What is said letter by letter
  stays (ATM, EBT, POS, CBD, 12OZ).
* In any other name a word that has a capital was written so on purpose
  ("McDonald", "ATM Fee") and stays; a word without one gets it. Three
  of the short forms are words too (UPS, SNAP, MO): in small letters
  they are the word ("top-ups", "snap peas", "6 mo warranty").
* ``was``: the name until now. A person who changes nothing but the
  capitals means them ("Otb" to "OTB").

Names are compared without capitals everywhere, so this never makes two
names one or one name two. The screen's own fixed words are written this
way in ``StoreBook.Models.FIELD_GROUPS`` and in the SPA's ``en.ts``.
"""
from __future__ import annotations

import re
import unicodedata

# Said letter by letter, and with a vowel in them (or longer than
# three), so nothing else tells them from a word.
SHORT_FORMS = frozenset((
    "AA", "AAA", "ABC", "ACH", "ATM", "EBT", "EFS", "EFT", "HBA", "ID",
    "LED", "MO", "MSB", "NACS", "OTC", "OTP", "POS", "SNAP", "UPC", "UPS", "USA",
    "USB", "USPS", "UV", "VIP", "WIC", "WU",
))
# Of those, the ones that are a word as well.
_WORDS_TOO = frozenset(("MO", "SNAP", "UPS"))
# No vowel in them, and yet words.
_WORDS = frozenset((
    "CT", "DR", "FT", "JR", "LB", "LBS", "MR", "MRS", "PK", "PKG", "SR", "ST",
))
# A run of letters and digits, what follows an apostrophe with it.
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


def _has_vowel(word: str) -> bool:
    plain = unicodedata.normalize("NFD", word)
    return any(c in "AEIOU" for c in plain) or "Y" in plain[1:]


def _by_letter(word: str) -> bool:
    """Whether a word in capitals is said letter by letter."""
    return word in SHORT_FORMS or (
        len(word) <= 3 and word not in _WORDS and not _has_vowel(word)
    )


def _raised(word: str) -> str:
    first = word[0].upper()
    # "ß" has no capital of one letter.
    return (first if len(first) == 1 else word[0]) + word[1:]


def _lowered(word: str) -> str:
    """A word out of a name written all in capitals."""
    if any(c.isdigit() for c in word) or _by_letter(word):
        return word
    if len(word.lower()) != len(word):  # "İ" is two letters when small.
        return word
    small = _raised(word.lower())
    # O'Brien, L'Oreal; but Men's.
    return re.sub(
        r"^([DLO]['’])(\w)", lambda m: m.group(1) + m.group(2).upper(), small,
    )


def _written(word: str) -> str:
    """A word out of a name written in small and large letters."""
    if word != word.lower():
        return word
    if word.upper() in SHORT_FORMS - _WORDS_TOO:
        return word.upper()
    return _raised(word)


def _plain(name: str) -> str:
    return " ".join(name.split()).lower()


def capital_words(name: str, was: str = "") -> str:
    """``name`` with every word starting with a capital. It never gets
    longer (its column has an end), and its spaces stay."""
    # An accent may come as a sign of its own, which would end the word.
    text = unicodedata.normalize("NFC", str(name or ""))
    same = bool(was) and _plain(text) == _plain(str(was))
    if not same and text.upper() == text and text.lower() != text:
        change = _lowered
    else:
        change = _written
    return _WORD.sub(lambda m: change(m.group()), text)


__all__ = ["SHORT_FORMS", "capital_words"]
