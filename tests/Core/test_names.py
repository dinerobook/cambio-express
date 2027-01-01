"""``capital_words``: every word of a name starts with a capital."""
from __future__ import annotations

import random

import pytest

from api.Core.Names import SHORT_FORMS, capital_words


@pytest.mark.parametrize(("typed", "shown"), [
    # As a register writes it.
    ("LOTTO PAID IN", "Lotto Paid In"),
    ("CHECK CASH", "Check Cash"),
    ("TAXABLE ITEMS", "Taxable Items"),
    ("NON-TAX", "Non-Tax"),
    ("DRY GOODS", "Dry Goods"),
    ("FRZN FOOD", "Frzn Food"),
    ("PAPER/PLASTIC", "Paper/Plastic"),
    ("HOT & COLD (DELI)", "Hot & Cold (Deli)"),
    ("LOTERÍA PAGADA", "Lotería Pagada"),
    ("MEN'S GLOVES", "Men's Gloves"),
    ("O'BRIEN SNACKS", "O'Brien Snacks"),
    ("LOTTO_SALES", "Lotto_Sales"),
    # Said letter by letter.
    ("ATM FEE", "ATM Fee"),
    ("EBT FOOD", "EBT Food"),
    ("POS", "POS"),
    ("CBD", "CBD"),
    ("TV", "TV"),
    ("DR PEPPER", "Dr Pepper"),
    ("A&W", "A&W"),
    ("12OZ CAN", "12OZ Can"),
    ("FUEL 1", "Fuel 1"),
    # As a person types it.
    ("lotto paid in", "Lotto Paid In"),
    ("Sales tax", "Sales Tax"),
    ("Pay-ins", "Pay-Ins"),
    ("atm fee", "ATM Fee"),
    ("ATM commission", "ATM Commission"),
    ("McDonald coffee", "McDonald Coffee"),
    ("iPhone cases", "iPhone Cases"),
    ("LOTTERY ticket", "LOTTERY Ticket"),
    ("12oz can", "12oz Can"),
    ("ünlü çay", "Ünlü Çay"),
    # A word and a short form: in small letters it is the word.
    ("Phone top-ups", "Phone Top-Ups"),
    ("snap peas", "Snap Peas"),
    ("6 mo warranty", "6 Mo Warranty"),
    ("UPS shipping", "UPS Shipping"),
    ("MO FEE", "MO Fee"),
    # An accent that came as a sign of its own (text from a Mac).
    ("loteri\u0301a pagada", "Loter\u00eda Pagada"),
    # Nothing to do.
    ("Lottery Paid Out", "Lottery Paid Out"),
    ("7", "7"), ("", ""), ("—", "—"),
])
def test_every_word_starts_with_a_capital(typed: str, shown: str) -> None:
    assert capital_words(typed) == shown


def test_a_letter_without_a_capital_of_its_own_stays() -> None:
    """A name never gets longer: its column has an end."""
    assert capital_words("ßabc ŉame") == "ßabc ŉame"
    assert capital_words("İ" * 80) == "İ" * 80
    assert capital_words("İSTANBUL ÇAY") == "İSTANBUL Çay"


def test_only_the_capitals_changed_means_them() -> None:
    assert capital_words("OTB", was="Otb") == "OTB"
    assert capital_words("OTB", was="OTB") == "OTB"
    assert capital_words("OTB sales", was="Otb Sales") == "OTB Sales"
    # A short form in small letters is read as in a new name.
    assert capital_words("atm fee", was="ATM Fee") == "ATM Fee"
    # Another name is a new name.
    assert capital_words("OTB", was="Beer") == "Otb"


def test_a_name_never_becomes_another_one() -> None:
    """Said again it stays, it is the same name without its capitals,
    and it is as long as it was."""
    rng = random.Random(7)
    parts = [*sorted(SHORT_FORMS), "beer", "WINE", "Café", "straße", "o'neil", "12", "é"]
    for _ in range(3000):
        name = rng.choice([" ", "-", "/", " & "]).join(
            rng.choice([str, str.upper, str.lower, str.title])(rng.choice(parts))
            for _ in range(rng.randint(1, 4))
        )
        once = capital_words(name)
        assert capital_words(once, was=once) == once
        assert len(once) == len(name), name
        assert once.casefold() == name.casefold(), name


def test_a_space_more_is_still_the_same_name():
    assert capital_words("BOTTLE REFUNDS", was="Bottle  Refunds") == "BOTTLE REFUNDS"
