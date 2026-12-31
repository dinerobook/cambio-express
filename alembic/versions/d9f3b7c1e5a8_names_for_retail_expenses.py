"""Retail's expense names, copied out of the money services' list

What a store typed on the Retail P&L, the figures it changed there and
what it left out all point at a P&L category of the money services
(``pl_...``, ``plc_<id>``). Each one in use becomes a name of the
store's own Retail list and the rows move onto it, so no month's figure
moves:

* two old names that are one word stay two ("Rent", "Rent 2"): names
  never merge money;
* an archived one comes as deleted: its amounts keep the name;
* one that means fuel bought or the lottery's commission becomes the
  built-in kind it already counted as;
* the store's own names nobody used yet come too, but not the
  ready-made money services ones.

A shop without money services has no other P&L, so its bank rows and
rules move as well. A store with money services keeps those: there the
category says whose P&L a row is on.

A shop picked "Cash payroll", "Credit card fees" and "Taxes and
licenses" out of the money services' lines. Its own list starts empty,
so those names join the superadmin's starting lists for shops, to tick.

The switch ``module_check_cashing`` is gone (returned checks follow
money services): its stored rows go.

Data only. Run again it finds nothing left to do. There is no way back:
the old slugs are not kept (go forward, never past this one). A
migration never imports application code; the lists below are held to
the application's by ``tests/Modules/RetailPL/test_expense_migration.py``.

Revision ID: d9f3b7c1e5a8
Revises: c7e1a5d9b3f6
Create Date: 2026-12-30 18:10:00.000000

"""
import re
from datetime import datetime, timezone
from typing import Any, Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd9f3b7c1e5a8'
down_revision: Union[str, None] = 'c7e1a5d9b3f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_GONE_FLAG = "module_check_cashing"
_MS, _DC = "module_money_services", "module_day_close"
# Business type → (money services on, Daily book on).
MODULES = {
    "cstore": (False, True), "gas_station": (False, True),
    "grocery": (False, True), "msb_hybrid": (True, False),
}
SHOPS = ("cstore", "gas_station", "grocery")

# The built-in lines, in the P&L's order: slug → (field, name, income).
LINES: dict[str, tuple[str, str, bool]] = {
    "pl_bill_payment_charge": ("bill_payment_charge", "Bill payments", True),
    "pl_phone_recargas": ("phone_recargas", "Phone top-ups", True),
    "pl_boost_mobile": ("boost_mobile", "Boost Mobile", True),
    "pl_return_check_hold_fees": (
        "return_check_hold_fees", "Return check hold fees", True),
    "pl_rebates_commissions": (
        "rebates_commissions", "Rebates and bonuses", True),
    "pl_mt_commission_in_bank": ("mt_commission_in_bank", "Commissions", True),
    "pl_other_income_1": ("other_income_1", "Other income 1", True),
    "pl_other_income_2": ("other_income_2", "Other income 2", True),
    "pl_other_income_3": ("other_income_3", "Other income 3", True),
    "pl_credit_card_fees": ("credit_card_fees", "Credit card fees", False),
    "pl_money_order_rent": ("money_order_rent", "Money order rent", False),
    "pl_emaginenet_tech": ("emaginenet_tech", "Software", False),
    "pl_irs_payroll_tax": ("irs_payroll_tax", "IRS payroll tax", False),
    "pl_texas_workforce": ("texas_workforce", "State unemployment tax", False),
    "pl_other_taxes": ("other_taxes", "Taxes and licenses", False),
    "pl_accounting_charges": ("accounting_charges", "Professional fees", False),
    "pl_other_expense_1": ("other_expense_1", "Other expense 1", False),
    "pl_other_expense_2": ("other_expense_2", "Other expense 2", False),
    "pl_other_expense_3": ("other_expense_3", "Other expense 3", False),
    "pl_other_expense_4": ("other_expense_4", "Other expense 4", False),
    "pl_other_expense_5": ("other_expense_5", "Other expense 5", False),
}
# What the statement read a name as until now, by the name.
MEANT = {"fuel purchases": "fuel", "lottery commission": "lottery"}
_COMMISSION = re.compile(r"commis|comisi", re.I)
_LOTTERY = re.compile(r"lott|loter|scratch|raspad", re.I)
# The names that are built in now: none is copied for nobody to use.
BUILT_IN = (
    "goods bought for the store", "mercancía comprada para la tienda",
    "fuel bought", "combustible comprado", "fuel purchases",
    "lottery commission", "comisión de lotería",
    "bank charges", "cargos bancarios",
)

# What a shop pays for that money services has lines of its own for.
SHOP_NAMES = (
    "Payroll", "Payroll taxes", "Credit card fees", "Taxes and licenses",
)

_store = sa.table("tenancy_store", sa.column("id"), sa.column("business_type"))
_flag = sa.table(
    "billing_feature_flag", sa.column("key"), sa.column("enabled_by_default"),
)
_override = sa.table(
    "billing_store_feature_override", sa.column("store_id"),
    sa.column("flag_key"), sa.column("enabled"),
)
_label = sa.table(
    "msb_monthly_line_label", sa.column("store_id"), sa.column("field"),
    sa.column("label"), sa.column("hidden_at"),
)
_old = sa.table(
    "msb_monthly_pl_category", sa.column("id"), sa.column("store_id"),
    sa.column("name"), sa.column("section"), sa.column("archived_at"),
)
_template = sa.table(
    "msb_category_template", sa.column("business_type"), sa.column("name"),
    sa.column("section"), sa.column("parent"), sa.column("position"),
    sa.column("created_at"), sa.column("updated_at"),
)
_new = sa.table(
    "retail_expense_category", sa.column("id", sa.Integer),
    sa.column("store_id", sa.Integer), sa.column("name", sa.String),
    sa.column("section", sa.String), sa.column("deleted_at", sa.DateTime),
    sa.column("created_at", sa.DateTime),
)


def _slugs(table: str, column: str) -> Any:
    return sa.table(table, sa.column("store_id"), sa.column(column)), column


_ENTRY = _slugs("retail_pl_entry", "slug")
_OFF_LINE = _slugs("retail_pl_bank_line", "slug")
_FIGURE = _slugs("retail_pl_figure", "key")
_TXN = _slugs("bank_transaction", "category_slug")
_RULE = _slugs("bank_rule", "target_kind")


def _key(name: object) -> str:
    return " ".join(str(name or "").split()).casefold()


def _kind(name: str, income: bool) -> str | None:
    """fuel | lottery for a name the statement read as that."""
    found = MEANT.get(_key(name))
    if found is None and income and _COMMISSION.search(name) \
            and _LOTTERY.search(name):
        return "lottery"
    return found


def _used(bind: sa.Connection, where: Any, store_id: int) -> list[str]:
    table, column = where
    return [
        str(slug) for (slug,) in bind.execute(
            sa.select(table.c[column]).where(
                table.c.store_id == store_id, table.c[column].isnot(None),
            ).distinct(),
        )
    ]


class _Names:
    """One store's Retail list while it is filled."""

    def __init__(self, bind: sa.Connection, store_id: int, now: datetime):
        self.bind, self.store_id, self.now = bind, store_id, now
        rows = bind.execute(sa.select(
            _new.c.name, _new.c.deleted_at,
        ).where(_new.c.store_id == store_id)).all()
        self.active = {_key(n) for n, gone in rows if gone is None}
        self.ever = {_key(n) for n, _gone in rows}

    def add(self, name: str, income: bool, *, deleted: bool = False) -> str:
        """A new row, its name numbered when it is taken. Its slug."""
        text = " ".join(name.split())[:60] or "No name"
        if not deleted:
            base, n = text, 1
            while _key(text) in self.active or _key(text) in BUILT_IN:
                n += 1
                text = f"{base[:56].rstrip()} {n}"
            self.active.add(_key(text))
        self.ever.add(_key(text))
        made = self.bind.execute(_new.insert().values(
            store_id=self.store_id, name=text,
            section="income" if income else "expense",
            deleted_at=self.now if deleted else None, created_at=self.now,
        ).returning(_new.c.id)).scalar_one()
        return f"rec_{made}"


def _move_store(
    bind: sa.Connection, store_id: int, *, shop_only: bool,
    ready_made: set[str], now: datetime,
) -> None:
    labels: dict[str, str] = {}
    hidden: set[str] = set()
    for field, label, hidden_at in bind.execute(sa.select(
        _label.c.field, _label.c.label, _label.c.hidden_at,
    ).where(_label.c.store_id == store_id)):
        if str(label or "").strip():
            labels[str(field)] = str(label).strip()
        if hidden_at is not None:
            hidden.add(str(field))
    # Every old category: slug → (name, income, still offered).
    old: dict[str, tuple[str, bool, bool]] = {
        slug: (labels.get(field, name), income, field not in hidden)
        for slug, (field, name, income) in LINES.items()
    }
    own: list[str] = [s for s, (field, _n, _i) in LINES.items() if field in labels]
    for cid, name, section, archived in bind.execute(sa.select(
        _old.c.id, _old.c.name, _old.c.section, _old.c.archived_at,
    ).where(_old.c.store_id == store_id).order_by(_old.c.id)):
        old[f"plc_{cid}"] = (str(name), str(section) == "income", archived is None)
        if _key(name) not in ready_made:
            own.append(f"plc_{cid}")

    typed = set(_used(bind, _ENTRY, store_id))
    changed = set(_used(bind, _FIGURE, store_id))
    left_out = set(_used(bind, _OFF_LINE, store_id))
    rules = set(_used(bind, _RULE, store_id)) if shop_only else set()
    bank = rules | set(_used(bind, _TXN, store_id)) if shop_only else rules
    names = _Names(bind, store_id, now)
    moved: dict[str, str] = {}
    for slug, (name, income, offered) in old.items():
        kind = _kind(name, income)
        if kind is None:
            if slug in typed | changed | left_out | bank:
                # A rule still puts rows on it: it stays in the lists.
                moved[slug] = names.add(
                    name, income, deleted=not offered and slug not in rules)
            continue
        # It counted as fuel or the lottery already. A changed figure of
        # that very line counted for nothing: it stays named as it was.
        if slug in changed:
            gone = names.add(name, income, deleted=True)
            _put(bind, _FIGURE, store_id, slug, gone)
        if slug in typed:
            _put(bind, _ENTRY, store_id, slug, kind)
        if slug in left_out:
            table, column = _OFF_LINE
            bind.execute(table.delete().where(
                table.c.store_id == store_id, table.c[column] == slug))
        if slug in bank:
            _put(bind, _TXN, store_id, slug, f"rec_{kind}")
            _put(bind, _RULE, store_id, slug, f"rec_{kind}")
    for slug, to in moved.items():
        for where in (_ENTRY, _FIGURE, _OFF_LINE):
            _put(bind, where, store_id, slug, to)
        if shop_only:
            _put(bind, _TXN, store_id, slug, to)
            _put(bind, _RULE, store_id, slug, to)
    # Names of its own nobody used yet, once each.
    for slug in own:
        name, income, offered = old[slug]
        if (
            slug not in moved and offered and _kind(name, income) is None
            and _key(name) not in names.ever and _key(name) not in BUILT_IN
        ):
            names.add(name, income)


def _put(
    bind: sa.Connection, where: Any, store_id: int, old: str, new: str,
) -> None:
    table, column = where
    bind.execute(table.update().where(
        table.c.store_id == store_id, table.c[column] == old,
    ).values({column: new}))


def _more_starting_names(
    bind: sa.Connection, lists: dict[str, set[str]], now: datetime,
) -> None:
    """At the top of each shop's list, right under its first name. A
    list the superadmin emptied stays empty."""
    for kind in SHOPS:
        have = lists.get(kind)
        if not have:
            continue
        first = bind.execute(sa.select(sa.func.min(_template.c.position)).where(
            _template.c.business_type == kind)).scalar_one()
        for name in SHOP_NAMES:
            if _key(name) not in have:
                bind.execute(_template.insert().values(
                    business_type=kind, section="expense", name=name, parent="",
                    position=first, created_at=now, updated_at=now))


def upgrade() -> None:
    bind = op.get_bind()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    default = {
        str(k): bool(on) for k, on in bind.execute(
            sa.select(_flag.c.key, _flag.c.enabled_by_default))
    }
    said = {
        (int(sid), str(k)): bool(on) for sid, k, on in bind.execute(
            sa.select(
                _override.c.store_id, _override.c.flag_key, _override.c.enabled,
            ).where(_override.c.flag_key.in_((_MS, _DC))))
    }
    lists: dict[str, set[str]] = {}
    for kind, name in bind.execute(
        sa.select(_template.c.business_type, _template.c.name),
    ):
        lists.setdefault(str(kind), set()).add(_key(name))
    with_rows = {
        int(sid)
        for table, _column in (_ENTRY, _OFF_LINE, _FIGURE)
        for (sid,) in bind.execute(sa.select(table.c.store_id).distinct())
    }
    for store_id, kind in bind.execute(
        sa.select(_store.c.id, _store.c.business_type).order_by(_store.c.id),
    ).all():
        sid = int(store_id)
        bundle = MODULES.get(str(kind or ""))

        def on(flag: str, at: int) -> bool:
            if (sid, flag) in said:
                return said[(sid, flag)]
            return bundle[at] if bundle else default.get(flag, True)

        money_services, daily_book = on(_MS, 0), on(_DC, 1)
        if not daily_book and sid not in with_rows:
            continue
        shop = str(kind) if kind in SHOPS else SHOPS[0]
        _move_store(
            bind, sid, shop_only=daily_book and not money_services,
            ready_made=lists.get("msb", set()) - lists.get(shop, set()),
            now=now,
        )
    _more_starting_names(bind, lists, now)
    bind.execute(_flag.delete().where(_flag.c.key == _GONE_FLAG))
    bind.execute(_override.delete().where(_override.c.flag_key == _GONE_FLAG))


def downgrade() -> None:
    """Nothing to undo: the names are the store's own now."""
