"""Which cards a person chose for their own Dashboard (owner,
2027-01-01: "give users options to add or remove widgets").

Only what differs from the standard Dashboard is kept, as one short text
on the person's own login ("bank,-profit": bank added, profit taken
off), so someone who changes nothing stores nothing, and a card made
later shows to everybody it is standard for. A choice never opens
anything: a card still needs its own box and module
(``Dashboard/SCENARIOS.md``).
"""
from typing import Any, get_args

from sqlalchemy.orm import Session

from api.Modules.Dashboard.Requests import CardKey, DashboardCards

CARD_KEYS: tuple[str, ...] = get_args(CardKey)


def read_cards(stored: str | None) -> dict[str, list[str]]:
    """The choice kept; a card that is no longer made is skipped."""
    words = [w for w in (stored or "").split(",") if w]
    return {
        "show": [w for w in words if w in CARD_KEYS],
        "hide": [w[1:] for w in words if w[:1] == "-" and w[1:] in CARD_KEYS],
    }


def save_cards(db: Session, user: Any, cards: DashboardCards) -> dict[str, list[str]]:
    """Replace the person's choice; the standard Dashboard is NULL."""
    words = [k for k in CARD_KEYS if k in cards.show and k not in cards.hide]
    words += [f"-{k}" for k in CARD_KEYS if k in cards.hide]
    user.dashboard_cards = ",".join(words) or None
    db.commit()
    return read_cards(user.dashboard_cards)
