"""DayClose — what a department is, from its name and its type.

A person picks one of five types (owner, 2026-12-23): Merchandise,
Lottery, Service, Fuel, Misc (Other Income). Behind them sit the rules
(``DepartmentType``: a money order is owed, its fee is income), which
nobody is asked about and nobody sees.

* ``guess_kind``: the rule row a name says, or None when it could be
  more than one thing (phone card, gift card, ATM, MO, WU). A name with
  nothing about money in it is store sales.
* ``suggest``: what the form starts with while a name is typed: the
  type, the "Negative department" tick and the commission. The form also
  says so by name when the person picks another type ("Money Order Fee"
  under Misc). The person decides.
* ``kind_for``: the rule row of a saved department: its type, whether
  it is a negative department, how much of it the store keeps (all: a
  fee; nothing: money handed on; a part: a commission), and only between
  what is left its name.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from api.Modules.DayClose.Models import COMMISSION_TYPE, OUT_MONEY_TYPE

_LOTTERY = (" LOTTER", " LOTER", " LOTTO", " SCRATCH", " POWERBALL", " MEGA MILLION")
# Draw games from the lottery terminal; anything else is scratch tickets.
_DRAW = (" LOTTO", " ONLINE", " DRAW", " POWERBALL", " MEGA MILLION", " TERMINAL")
_PAID = (
    " PAID", " PAYOUT", " PAY OUT", " CASH", " WIN", " REDEEM", " PRIZE", " PREMIO",
    " PD ", " PAY ", " PAYOFF", " OUT ", " PAGAD", " PAGO",
)
_FEE = (" FEE ", " FEES ", " CHARGE ", " CHARGES ", " SURCHARGE")
_MONEY_ORDER = (" MONEY ORDER", " MONEYORDER", " MNY ORDER")
_TRANSFER = (
    " TRANSFER", " MONEY TRANS", " WIRE ", " WIRES ", " REMIT", " INTERMEX",
    " BARRI ", " WESTERN UNION", " MONEYGRAM", " MONEY GRAM", " RIA ",
    " ENVIO ", " ENVIOS ",
)
_BILL = (" BILL PAY", " BILLPAY", " BILL PMT")
_CHECK = (" CHECK ", " CHECKS ", " CHEQUE")
_CHECK_CASHED = (" CHECK CASH", " CHECKS CASH", " CHEQUE CASH", " CHEQUES CASH")
_GAS = (
    " FUEL", " GAS ", " GASOLIN", " DIESEL", " UNLEADED", " KEROSENE", " GAS PUMP",
)
# Gas in the name, sold off the shelf.
_GAS_GOODS = (
    " ADDITIVE", " TREATMENT", " FLUID", " OIL ", " OILS ", " CAN ", " CANS ", " CAP ",
    " PROPANE", " BUTANE", " LIGHTER", " CARD", " GAS STATION",
)
# Not goods, not a service: what the owner puts under Misc.
_TAKEN_OFF = (" COUPON", " CUPON", " PROMO DISCOUNT", " LOYALTY", " REWARDS ")
# "Store discount" is one; "Discount cigarettes" are cigarettes.
_ENDS_TAKEN_OFF = (" DISCOUNT ", " DISCOUNTS ")
_BOTTLE = (" BOTTLE", " CAN ", " CANS ", " KEG ", " KEGS ")
_GIVEN_BACK = (" DEPOSIT", " RETURN", " REFUND", " REDEEM", " REDEMPTION")
_MISC = (
    " DONATION", " CHARITY", " DRIVE OFF", " DRIVEOFF", " STORE SUPPL",
    " OFFICE SUPPL", " STORE USE",
)
_ASK = (
    " PHONE CARD", " CALLING CARD", " PREPAID", " GIFT CARD", " GIFTCARD",
    " DEPOSIT", " ATM", " TOP UP", " TOPUP", " RECHARGE", " RECARGA", " RELOAD",
    " BILL ", " BILLS ", " PAYOUT", " PAY OUT", " PAID OUT", " MONEY ", " GIRO",
    " MO ", " MT ", " WU ", " MG ", " BITCOIN", " CRYPTO", " PAY IN", " PAID IN",
    " CASH BACK", " CASHBACK", " COMMISSION", " TIPS ", " SUPPLIES",
)


def _words(name: str) -> str:
    return " " + re.sub(r"[^A-Z0-9]+", " ", name.upper()).strip() + " "


def _has(words: str, any_of: Iterable[str]) -> bool:
    return any(w in words for w in any_of)


def _lottery(words: str) -> str:
    # "Lottery Paid In" is the tickets sold.
    paid = _has(re.sub(r" (PAID|PAY|PD) IN ", " ", words), _PAID)
    game = "lotto" if _has(words, _DRAW) else "lottery"
    return f"{game}_cash" if paid else f"{game}_sell"


def _service(words: str) -> str | None:
    """A money service the name spells out: the fee, or the money."""
    fee = _has(words, _FEE)
    if _has(words, _MONEY_ORDER) or (fee and " MO " in words):
        return "money_order_fee" if fee else "money_order"
    if _has(words, _TRANSFER) or (fee and " MT " in words):
        return "money_transfer_fee" if fee else "money_transfer"
    if fee and _has(words, _CHECK):
        return "check_cash_fee"
    if _has(words, _CHECK_CASHED):
        return OUT_MONEY_TYPE
    if _has(words, _BILL) and not fee:
        return "other_money"
    return "service" if fee else None


def _taken_off(words: str) -> bool:
    return _has(words, _TAKEN_OFF) or words.endswith(_ENDS_TAKEN_OFF)


def _misc(words: str) -> bool:
    return _taken_off(words) or _has(words, _MISC) or (
        _has(words, _BOTTLE) and _has(words, _GIVEN_BACK)
    )


def guess_kind(name: str) -> str | None:
    """The starting type a department's name says, None = ask."""
    words = _words(name)
    if len(words.strip()) <= 2:
        return None
    if _has(words, _LOTTERY):
        return _lottery(words)
    service = _service(words)
    if service is not None:
        return service
    if _misc(words):
        return "misc"
    if _has(words, _CHECK) or _has(words, _ASK):
        return None
    if _has(words, _GAS):
        return None if _has(words, _GAS_GOODS) else "fuel"
    return "merchandise"


def names_itself(name: str) -> bool:
    """Whether the name itself says what the department is. False when
    it is called goods only because nothing in it said otherwise (KEY
    COPY, WINNERS): no reason to doubt what a person or a file said."""
    return guess_kind(name) not in (None, "merchandise")


def says_negative(name: str) -> bool:
    """Whether the register sends this one as a minus: money handed to
    the customer (prizes, a check cashed, a coupon, a bottle returned)."""
    words = _words(name)
    kind = guess_kind(name)
    if kind in ("lottery_cash", "lotto_cash", OUT_MONEY_TYPE):
        return True
    return kind == "misc" and (
        _taken_off(words)
        or _has(words, (" RETURN", " REFUND", " REDEEM", " REDEMPTION"))
    )


_FEES = ("money_order_fee", "money_transfer_fee", "check_cash_fee", "service")
_HANDED_ON = ("money_order", "money_transfer", "other_money")


def says_what_is_kept(name: str) -> bool:
    """Whether the name of a service says how much of it is the store's:
    all of a fee, none of a money order."""
    return guess_kind(name) in (*_FEES, *_HANDED_ON)


def _fits(group: str, negative: bool, kept: float | None) -> Sequence[str]:
    """The starting types a department may be, the last one when its name
    says none of them. ``kept``: the share the store keeps (1 = all of
    it, 0 = none, None = nobody said)."""
    if group == "lottery":
        return ("lotto_cash", "lottery_cash") if negative else (
            "lotto_sell", "lottery_sell",
        )
    if group != "services":
        return (group,)
    if negative:
        return (OUT_MONEY_TYPE,)
    if kept is None:
        # A name that says none of them: nothing is income until a
        # person says how much of it is.
        return (*_HANDED_ON, *_FEES, COMMISSION_TYPE)
    if kept >= 1:
        return _FEES
    if kept > 0:
        return ("money_order", "money_transfer", COMMISSION_TYPE)
    return _HANDED_ON


def _still(typ: Any, negative: bool, kept: float | None) -> bool:
    """Whether a department may stay on the rule row it has. A row whose
    sales are for others earns any percent, a fee's 100 too; one that is
    all the store's cannot earn less."""
    if typ.book_side == "out":
        return negative
    if negative:
        return bool(typ.allow_negative_sales)
    return not (
        typ.group_key == "services" and typ.revenue_mode == "full_sale"
        and kept is not None and kept < 1
    )


def kind_for(
    types: Iterable[Any], group: str, name: str, *, negative: bool,
    kept: float | None, current: str | None = None,
) -> str | None:
    """The key of the rule row for a department of type ``group``
    called ``name``. ``current``: the one it has, kept while the answers
    allow it, whatever its name reads like now: its place on the Daily
    book and its old days hang on it, so a save that changes nothing (or
    only the name) must not move it. None = no such type, or one with no
    rule row at all."""
    here = {
        str(t.key): t for t in types if str(t.group_key) == group
    }
    if current in here and _still(here[current], negative, kept):
        return current
    fits = [k for k in _fits(group, negative, kept) if k in here]
    said = guess_kind(name)
    if group == "lottery":
        game = "lotto" if _has(_words(name), _DRAW) else "lottery"
        said = f"{game}_{'cash' if negative else 'sell'}"
    if said in fits:
        return said
    if fits:
        return fits[-1]
    same_side = [k for k, t in here.items() if (t.book_side == "out") == negative]
    return next(iter([*same_side, *here]), None)


@dataclass(frozen=True)
class Suggestion:
    """What a department's form starts with. ``type_group`` None: the
    name could be more than one type, a person picks it."""
    type_group: str | None
    negative: bool = False
    # What the store keeps, a fraction. None = nothing to start with.
    commission_rate: float | None = None
    # The name says it itself (``names_itself``).
    sure: bool = False


def suggest(name: str, types: Iterable[Any]) -> Suggestion:
    held = {str(t.key): t for t in types}
    kind = guess_kind(name)
    typ = held.get(kind or "")
    if typ is None:
        return Suggestion(None)
    return Suggestion(
        str(typ.group_key), says_negative(name),
        1.0 if kind in _FEES else float(typ.commission_rate or 0) or None,
        names_itself(name),
    )


__all__ = [
    "Suggestion", "guess_kind", "kind_for", "names_itself", "says_negative",
    "says_what_is_kept", "suggest",
]
