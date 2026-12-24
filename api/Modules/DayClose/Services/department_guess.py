"""DayClose — what a department is, from its name.

The department form asks two things only: does the money come In or go
Out, and does the store keep a commission (owner, 2026-12-23: "usko
srif yeh dikhaye k in mein jayega k out mein aur commission ha k
nahi"). The type behind them (Lottery or Lotto, money order or its fee)
is worked out here and never shown.

* ``guess_kind``: the type a name says, or None when a person has to
  say it. A name with nothing about money in it is store sales. A name
  that could be either (phone card, gift card, deposit, ATM, MO, WU) is
  asked, never guessed. "Check Cash" is the cash handed over for a
  check, Out; "Check Cash Fee" is what the store keeps, In (owner,
  2026-12-23).
* ``types_by_way``: the type a department of that name gets when a
  person says In, and when they say Out. Money that is only handed on
  (gift cards, transfers, checks cashed) never reads as store sales or
  takes from them: the form says what the P&L will do with it.

The minus sign plays no part: goods come in minus on a day of refunds.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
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
# Money that belongs to somebody else: none of it is a sale when it
# comes in, and paying it out takes nothing from the sales.
_HANDED_ON = (
    " MO ", " MT ", " WU ", " MG ", " MONEY ", " GIRO", " BILL ", " BILLS ",
    " DONATION", " CHARITY", " TIPS ", " BITCOIN", " CRYPTO", " PAID IN", " PAY IN",
)
# Sold off a rack, owed to the card's company less the store's share.
_CARDS = (
    " PHONE CARD", " CALLING CARD", " PREPAID", " GIFT CARD", " GIFTCARD",
    " TOP UP", " TOPUP", " RECHARGE", " RECARGA", " RELOAD",
)
# Cash handed over the counter for something as good as cash.
_CASHED = (" ATM", " CASH BACK", " CASHBACK")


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


def _comes_in(words: str, kind: str | None) -> str:
    """The starting type of a department whose money comes in."""
    if kind in ("lottery_cash", "lotto_cash"):
        return kind.replace("cash", "sell")
    if kind is not None and kind != OUT_MONEY_TYPE:
        return kind
    if " MO " in words:
        return "money_order"
    if _has(words, (" MT ", " WU ", " MG ")):
        return "money_transfer"
    if _has(words, _HANDED_ON) or _has(words, _CARDS):
        return "other_money"
    if _has(words, _CHECK):
        return "check_cash_fee"
    return "service" if _has(words, (" ATM", " COMMISSION")) else "merchandise"


def _goes_out(words: str, kind: str | None) -> str:
    """The starting type of a department whose money goes out."""
    if kind in ("lottery_sell", "lotto_sell"):
        return kind.replace("sell", "cash")
    if kind in ("lottery_cash", "lotto_cash", OUT_MONEY_TYPE):
        return kind
    if not _has(words, _FEE) and (
        kind in ("money_order", "money_transfer", "other_money")
        or _has(words, (*_HANDED_ON, *_CARDS, *_CHECK, *_CASHED))
    ):
        return OUT_MONEY_TYPE
    return "misc"               # a coupon, a bottle refund: off the sales


def types_by_way(name: str, types: Iterable[Any]) -> dict[str, str]:
    """``{"in": type key, "out": type key}``: what a department called
    ``name`` becomes when a person says its money comes in, or goes
    out. ``types`` are the superadmin's, in order; one the superadmin
    made wins when the department carries its name. "Sold for a
    commission" is never picked by a name: ticking the box picks it."""
    held = [t for t in types if t.key != COMMISSION_TYPE]
    words = _words(name)
    kind = guess_kind(name)
    want = {"in": _comes_in(words, kind), "out": _goes_out(words, kind)}
    out: dict[str, str] = {}
    for way, key in want.items():
        # Money goes out of a type on that side, or of one that allows it.
        fits = [t for t in held if (t.book_side == "out") == (way == "out")] + [
            t for t in held
            if way == "out" and t.book_side != "out" and t.allow_negative_sales
        ]
        keys = [str(t.key) for t in fits]
        named = [
            str(t.key) for t in fits
            if str(t.key) not in KNOWN and _named_in(words, t)
        ]
        picks = [*named, *(k for k in (key, *_FALLBACK[way]) if k in keys), *keys]
        if picks:
            out[way] = picks[0]
    return out


# The type taken when the superadmin deleted the one a name says.
_FALLBACK = {"in": ("merchandise",), "out": ("misc", OUT_MONEY_TYPE)}

# The starting types a name can say; the rest are the superadmin's own.
KNOWN = frozenset({
    "merchandise", "fuel", "lottery_sell", "lottery_cash", "lotto_sell",
    "lotto_cash", "money_order", "money_order_fee", "money_transfer",
    "money_transfer_fee", "check_cash_fee", "service", "misc", "other_money",
    OUT_MONEY_TYPE, COMMISSION_TYPE,
})


def suggest(name: str, types: Iterable[Any]) -> tuple[str | None, dict[str, str]]:
    """(the type the name says or None, the type for In and for Out). A
    type the superadmin deleted is never suggested; one the superadmin
    made is, when the department carries its name."""
    held = list(types)
    words = _words(name)
    own = [
        str(t.key) for t in held
        if str(t.key) not in KNOWN and _named_in(words, t)
    ]
    kind = own[0] if len(own) == 1 else guess_kind(name)
    return (
        kind if kind in {str(t.key) for t in held} else None,
        types_by_way(name, held),
    )


__all__ = ["guess_kind", "suggest", "types_by_way"]
