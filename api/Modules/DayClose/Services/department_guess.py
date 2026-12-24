"""DayClose — what a department is, from its name.

The department form asks one question, "What is this department?"
(owner, 2026-12-23), and answers it from the name first. The answers a
person sees are the superadmin's groups (``DepartmentTypeGroup``); the
type inside a group (Lottery or Lotto, money order or transfer) is
picked here, so nobody is asked to tell thirteen kinds apart.

* ``guess_kind``: the type a name says, or None when a person has to
  say it. A name with nothing about money in it is store sales. A name
  that could be either (Check Cash, phone card, gift card, deposit, ATM,
  MO, WU) is asked, never guessed.
* ``types_by_group``: for every group, the type a department of that
  name gets when a person picks the group.

The minus sign plays no part: goods come in minus on a day of refunds.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from api.Modules.DayClose.Models import COMMISSION_TYPE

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
_CHECK = (" CHECK ", " CHECKS ", " CHEQUE", " CHECK CASH")
_GAS = (
    " FUEL", " GAS ", " GASOLIN", " DIESEL", " UNLEADED", " KEROSENE", " GAS PUMP",
)
# Gas in the name, sold off the shelf.
_GAS_GOODS = (
    " ADDITIVE", " TREATMENT", " FLUID", " OIL ", " OILS ", " CAN ", " CANS ", " CAP ",
    " PROPANE", " BUTANE", " LIGHTER", " CARD",
)
_ASK = (
    " PHONE CARD", " CALLING CARD", " PREPAID", " GIFT CARD", " GIFTCARD",
    " DEPOSIT", " ATM", " TOP UP", " TOPUP", " RECHARGE", " RECARGA", " RELOAD",
    " BILL ", " BILLS ", " PAYOUT", " PAY OUT", " PAID OUT", " MONEY ", " GIRO",
    " MO ", " MT ", " WU ", " MG ", " BITCOIN", " CRYPTO", " PAY IN", " PAID IN",
    " CASH BACK", " CASHBACK", " COMMISSION", " DONATION", " CHARITY", " TIPS ",
    " COUPON", " DISCOUNT",
)
# The type each group starts from, when the name does not say.
_START = (
    "merchandise", "fuel", "lottery_sell", "lottery_cash", "other_money", "service",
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
    if _has(words, _BILL) and not fee:
        return "other_money"
    return "service" if fee else None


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
    if _has(words, _CHECK) or _has(words, _ASK):
        return None
    if _has(words, _GAS):
        return None if _has(words, _GAS_GOODS) else "fuel"
    return "merchandise"


def _named_in(words: str, typ: Any) -> bool:
    """A type the superadmin made whose name is in the department's."""
    name = _words(str(typ.name or ""))
    return len(name.strip()) > 2 and name in words


def types_by_group(name: str, types: Iterable[Any]) -> dict[str, str]:
    """``{group key: type key}``: what a department called ``name``
    becomes when a person picks the group. ``types`` are the
    superadmin's, in order. "Sold for a commission" is never picked by
    a name: ticking the commission box picks it."""
    words = _words(name)
    has_order = _has(words, _MONEY_ORDER) or " MO " in words
    has_transfer = _has(words, _TRANSFER) or _has(words, (" MT ", " WU ", " MG "))
    draw = _has(words, _DRAW)
    first = [
        *(("lotto_sell", "lotto_cash") if draw else ()),
        *(("money_order", "money_order_fee") if has_order else ()),
        *(("money_transfer", "money_transfer_fee") if has_transfer else ()),
        *(("check_cash_fee",) if _has(words, _CHECK) else ()),
        *_START,
    ]
    out: dict[str, str] = {}
    rows: dict[str, list[Any]] = {}
    for typ in types:
        rows.setdefault(str(typ.group_key), []).append(typ)
    for group, held in rows.items():
        keys = [str(t.key) for t in held if t.key != COMMISSION_TYPE]
        named = [
            str(t.key) for t in held
            if str(t.key) in keys and str(t.key) not in KNOWN and _named_in(words, t)
        ]
        picks = [*named, *(k for k in first if k in keys), *keys]
        if picks:
            out[group] = picks[0]
    return out


# The starting types a name can say; the rest are the superadmin's own.
KNOWN = frozenset({
    *_START, "lotto_sell", "lotto_cash", "money_order", "money_order_fee",
    "money_transfer", "money_transfer_fee", "check_cash_fee", "misc",
    COMMISSION_TYPE,
})


def suggest(name: str, types: Iterable[Any]) -> tuple[str | None, dict[str, str]]:
    """(the type the name says or None, the type for each group). A
    type the superadmin deleted is never suggested; one the superadmin
    made is, when the department carries its name."""
    held = list(types)
    by_group = types_by_group(name, held)
    words = _words(name)
    own = [
        str(t.key) for t in held
        if str(t.key) not in KNOWN and _named_in(words, t)
    ]
    kind = own[0] if len(own) == 1 else guess_kind(name)
    return (kind if kind in {str(t.key) for t in held} else None), by_group


__all__ = ["guess_kind", "suggest", "types_by_group"]
