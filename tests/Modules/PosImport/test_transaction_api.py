"""Transaction browsing endpoints (G-6).

The list and detail routes over ``pos_transaction``. Synthetic
fixtures only — never real Gilbarco journal data.

The load-bearing assertions here are about the void: a cancelled
line must be VISIBLE on the detail (that is why the screen exists)
and must never reach a money total (that is why it is dangerous).
"""
from datetime import date, datetime

import pytest

from api.Modules.PosImport.Models import (
    PosTransaction, PosTransactionLine, PosTransactionTender,
)
from tests._app import db, db_session
from tests.conftest import login_admin, make_employee_client

DAY = date(2025, 12, 8)


def _headers(token):
    return {"Authorization": f"Bearer {token}"}


def _admin(client, test_store_id):
    return _headers(login_admin(client, test_store_id))


def _seed(store_id, *, source_file, transaction_no, grand_cents,
          voided=False, kind="sale", register_id="1",
          cashier_id="3", day=DAY, description="CANDY BAR"):
    """One ticket with a real line, a tender, and optionally a
    voided line whose amount is deliberately large — if it ever
    leaks into a total the assertion will be unmissable."""
    txn = PosTransaction(
        store_id=store_id, business_date=day, source_file=source_file,
        kind=kind, register_id=register_id, cashier_id=cashier_id,
        till_id="0318", transaction_no=transaction_no,
        event_sequence_id="7",
        receipt_at=datetime(day.year, day.month, day.day, 13, 31, 38),
        gross_cents=grand_cents, net_cents=grand_cents, tax_cents=0,
        grand_total_cents=grand_cents, has_voided_line=voided,
    )
    db.session.add(txn)
    db.session.flush()
    db.session.add(PosTransactionLine(
        transaction_id=txn.id, store_id=store_id, business_date=day,
        line_seq=2, status="normal", pos_code="222222222222",
        description=description, quantity=1.0, amount_cents=grand_cents,
        actual_price_cents=grand_cents, merchandise_code="10",
    ))
    if voided:
        db.session.add(PosTransactionLine(
            transaction_id=txn.id, store_id=store_id, business_date=day,
            line_seq=1, status="cancel", pos_code="111111111111",
            description="VOIDED PREMIUM ITEM", quantity=1.0,
            amount_cents=500_00, actual_price_cents=500_00,
            merchandise_code="10",
        ))
    db.session.add(PosTransactionTender(
        transaction_id=txn.id, store_id=store_id, business_date=day,
        code="cash", sub_code="generic", amount_cents=grand_cents,
        is_change=False,
    ))
    db.session.flush()
    return txn.id


@pytest.fixture()
def seeded(client, test_store_id):
    with db_session():
        plain = _seed(
            test_store_id, source_file="PJR-1.xml",
            transaction_no="8945", grand_cents=300,
        )
        with_void = _seed(
            test_store_id, source_file="PJR-2.xml",
            transaction_no="8946", grand_cents=1200, voided=True,
            description="COFFEE LARGE",
        )
        db.session.commit()
    return {"plain": plain, "with_void": with_void}


# ── List ────────────────────────────────────────────────────


def test_list_returns_tickets_with_range_totals(
    client, test_store_id, seeded,
):
    h = _admin(client, test_store_id)
    resp = client.get(
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}",
        headers=h,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 2
    # $3.00 + $12.00 — and emphatically NOT the $500 voided line.
    assert body["total_grand"] == pytest.approx(15.00)
    assert body["voided_count"] == 1
    by_no = {r["transaction_no"]: r for r in body["rows"]}
    assert by_no["8945"]["has_voided_line"] is False
    assert by_no["8946"]["has_voided_line"] is True
    # The voided ticket has two lines; the count includes the void
    # because the operator is being told the ticket has one.
    assert by_no["8946"]["item_count"] == 2


def test_totals_cover_the_filtered_set_not_the_page(
    client, test_store_id, seeded,
):
    """A footer that only summed the visible page would disagree
    with the count printed beside it."""
    h = _admin(client, test_store_id)
    resp = client.get(
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}&per_page=1",
        headers=h,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["rows"]) == 1
    assert body["total"] == 2
    assert body["total_pages"] == 2
    assert body["total_grand"] == pytest.approx(15.00)


def test_voided_only_filter(client, test_store_id, seeded):
    h = _admin(client, test_store_id)
    resp = client.get(
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}&voided_only=true",
        headers=h,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    assert body["rows"][0]["transaction_no"] == "8946"


def test_search_matches_ticket_number_and_item_description(
    client, test_store_id, seeded,
):
    h = _admin(client, test_store_id)
    base = (
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}"
    )
    by_ticket = client.get(f"{base}&q=8945", headers=h).json()
    assert [r["transaction_no"] for r in by_ticket["rows"]] == ["8945"]

    # An item description only present on the second ticket.
    by_item = client.get(f"{base}&q=coffee", headers=h).json()
    assert [r["transaction_no"] for r in by_item["rows"]] == ["8946"]


def test_range_is_validated(client, test_store_id):
    h = _admin(client, test_store_id)
    backwards = client.get(
        "/api/v2/posimport/transactions?start=2025-12-08&end=2025-12-01",
        headers=h,
    )
    assert backwards.status_code == 422
    too_wide = client.get(
        "/api/v2/posimport/transactions?start=2024-01-01&end=2025-12-08",
        headers=h,
    )
    assert too_wide.status_code == 422
    malformed = client.get(
        "/api/v2/posimport/transactions?start=12/08/2025&end=2025-12-08",
        headers=h,
    )
    assert malformed.status_code == 422


# ── Detail ──────────────────────────────────────────────────


def test_detail_shows_the_void_but_excludes_it_from_money(
    client, test_store_id, seeded,
):
    """The point of the screen, and the trap in it, in one test."""
    h = _admin(client, test_store_id)
    resp = client.get(
        f"/api/v2/posimport/transactions/{seeded['with_void']}", headers=h,
    )
    assert resp.status_code == 200, resp.text
    txn = resp.json()["transaction"]

    statuses = {line["status"] for line in txn["lines"]}
    assert statuses == {"normal", "cancel"}, "the void must stay visible"
    voided = next(l for l in txn["lines"] if l["status"] == "cancel")
    assert voided["description"] == "VOIDED PREMIUM ITEM"
    assert voided["amount"] == pytest.approx(500.00)

    # …and the ticket's own money is untouched by it.
    assert txn["grand_total"] == pytest.approx(12.00)
    assert txn["has_voided_line"] is True
    assert [t["code"] for t in txn["tenders"]] == ["cash"]
    # Lines come back in register order.
    assert [l["line_seq"] for l in txn["lines"]] == [1, 2]


def test_detail_404s_for_another_stores_transaction(
    client, test_store_id, seeded,
):
    """Store scoping is the security property here — a ticket id is
    a small integer, so guessing one is trivial."""
    from api.Modules.Tenancy.Models import Store

    with db_session():
        other = Store(
            name="Other", slug="other-txn-store",
            email="other-txn@x.com", plan="basic",
        )
        db.session.add(other)
        db.session.commit()
        foreign = _seed(
            other.id, source_file="PJR-X.xml",
            transaction_no="9999", grand_cents=100,
        )
        db.session.commit()

    h = _admin(client, test_store_id)
    resp = client.get(
        f"/api/v2/posimport/transactions/{foreign}", headers=h,
    )
    assert resp.status_code == 404

    # The same scoping holds on the list.
    listed = client.get(
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}",
        headers=h,
    ).json()
    assert "9999" not in {r["transaction_no"] for r in listed["rows"]}


def test_detail_404s_for_an_unknown_id(client, test_store_id):
    h = _admin(client, test_store_id)
    assert client.get(
        "/api/v2/posimport/transactions/999999", headers=h,
    ).status_code == 404


# ── Permissions ─────────────────────────────────────────────


def test_cashier_can_read_tickets(client, test_store_id, seeded):
    """Deliberate: looking up "what was on ticket 4417?" is a
    reporting act, so it takes day_close.READ. Requiring the admin
    rights that BOOKING a day needs would put a routine customer
    question behind a manager."""
    emp_client, token = make_employee_client(test_store_id)
    resp = emp_client.get(
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}",
        headers=_headers(token),
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["total"] == 2

    detail = emp_client.get(
        f"/api/v2/posimport/transactions/{seeded['plain']}",
        headers=_headers(token),
    )
    assert detail.status_code == 200, detail.text


def test_anonymous_is_rejected(client, test_store_id, seeded):
    resp = client.get(
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}",
    )
    assert resp.status_code in (401, 403)


# ── Only sales and refunds are money ────────────────────────
#
# Passport writes a VoidEvent with the ticket's full
# TransactionTotalGrandAmount although nobody paid for it, and most of
# its lines as normal rather than cancelled ($2,022.78 over 228 voids
# in a real export). The void is listed; "Total rung" never adds it.

VOID_CENTS = 777_77
NO_DAY_CLOSE_READ = {
    "day_close": {
        "create": False, "read": False, "update": False, "delete": False,
    },
}


def _list(http, headers, **params):
    query = {"start": DAY.isoformat(), "end": DAY.isoformat(), **params}
    return http.get(
        "/api/v2/posimport/transactions?"
        + "&".join(f"{k}={v}" for k, v in query.items()),
        headers=headers,
    )


@pytest.fixture()
def with_void_ticket(test_store_id, seeded):
    with db_session():
        _seed(
            test_store_id, source_file="PJR-V.xml", transaction_no="8947",
            grand_cents=VOID_CENTS, kind="void",
        )
        db.session.commit()


def test_void_ticket_is_listed_but_not_rung(
    client, test_store_id, with_void_ticket,
):
    resp = _list(client, _admin(client, test_store_id))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 3
    assert "8947" in {r["transaction_no"] for r in body["rows"]}
    # $3.00 + $12.00 — not the $777.77 the void still carries.
    assert body["total_grand"] == pytest.approx(15.00)


def test_void_filter_lists_the_voids_and_rings_nothing(
    client, test_store_id, with_void_ticket,
):
    resp = _list(client, _admin(client, test_store_id), kind="void")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == 1
    assert body["rows"][0]["grand_total"] == pytest.approx(777.77)
    assert body["total_grand"] == 0


@pytest.mark.parametrize("kind", ["other", "financial"])
def test_register_opens_and_financial_events_are_not_rung(
    client, test_store_id, seeded, kind,
):
    """Both were $0 on every file of the real export; a site whose
    Passport writes a total on one still did not sell anything."""
    with db_session():
        _seed(
            test_store_id, source_file="PJR-O.xml", transaction_no="1",
            grand_cents=250_00, kind=kind,
        )
        db.session.commit()
    body = _list(client, _admin(client, test_store_id)).json()
    assert body["total"] == 3
    assert body["total_grand"] == pytest.approx(15.00)


def test_a_refund_still_nets_off_total_rung(
    client, test_store_id, with_void_ticket,
):
    with db_session():
        _seed(
            test_store_id, source_file="PJR-R.xml", transaction_no="8948",
            grand_cents=-500, kind="refund",
        )
        db.session.commit()
    body = _list(client, _admin(client, test_store_id)).json()
    assert body["total"] == 4
    # $3.00 + $12.00 − $5.00
    assert body["total_grand"] == pytest.approx(10.00)


def test_cashier_total_rung_leaves_the_void_out(
    client, test_store_id, with_void_ticket,
):
    emp_client, token = make_employee_client(test_store_id)
    resp = _list(emp_client, _headers(token))
    assert resp.status_code == 200, resp.text
    assert resp.json()["total_grand"] == pytest.approx(15.00)


def test_without_day_close_read_the_tickets_are_refused(
    client, test_store_id, with_void_ticket,
):
    emp_client, token = make_employee_client(
        test_store_id, permissions=NO_DAY_CLOSE_READ,
    )
    assert _list(emp_client, _headers(token)).status_code == 403


# ── Register times: the store's clock, sent as UTC ──────────


def _set_timezone(store_id, tz):
    from api.Modules.Tenancy.Models import Store
    with db_session():
        db.session.get(Store, store_id).timezone = tz
        db.session.commit()


def test_register_times_leave_as_utc_in_the_stores_zone(
    client, test_store_id, seeded,
):
    """The register writes its own wall clock (13:31 for a sale at
    1:31 PM in Texas). Sent as-is the page read it as UTC and showed
    07:31 — so the server turns it into UTC from the store's zone."""
    _set_timezone(test_store_id, "America/Chicago")
    h = _admin(client, test_store_id)
    rows = client.get(
        "/api/v2/posimport/transactions"
        f"?start={DAY.isoformat()}&end={DAY.isoformat()}",
        headers=h,
    ).json()["rows"]
    # Dec 8 is CST, UTC-6.
    assert {r["receipt_at"] for r in rows} == {"2025-12-08T19:31:38"}

    txn = client.get(
        f"/api/v2/posimport/transactions/{seeded['plain']}", headers=h,
    ).json()["transaction"]
    assert txn["receipt_at"] == "2025-12-08T19:31:38"


def test_register_times_are_unchanged_for_a_store_without_a_zone(
    client, test_store_id, seeded,
):
    _set_timezone(test_store_id, "")
    txn = client.get(
        f"/api/v2/posimport/transactions/{seeded['plain']}",
        headers=_admin(client, test_store_id),
    ).json()["transaction"]
    assert txn["receipt_at"] == "2025-12-08T13:31:38"


# ── A whole voided ticket is a void, not "with a voided item" ───────


@pytest.fixture()
def with_voided_whole_ticket(test_store_id, seeded):
    """A VoidEvent with a cancelled line: ``has_voided_line`` is set on
    it like on a sale with one item voided."""
    with db_session():
        _seed(
            test_store_id, source_file="PJR-VW.xml", transaction_no="8949",
            grand_cents=VOID_CENTS, kind="void", voided=True,
        )
        db.session.commit()


def test_a_voided_ticket_is_not_counted_as_one_with_a_voided_item(
    client, test_store_id, with_voided_whole_ticket,
):
    h = _admin(client, test_store_id)
    body = _list(client, h).json()
    # Only the sale with its coffee voided; the void ticket is a void.
    assert body["kind_counts"]["voided_items"] == 1
    assert body["kind_counts"]["void"] == 1
    assert body["voided_count"] == 1

    tab = _list(client, h, voided_only="true").json()
    assert [r["transaction_no"] for r in tab["rows"]] == ["8946"]
    assert tab["total"] == 1
    assert tab["total_grand"] == pytest.approx(12.00)


def test_tab_counts_and_totals_follow_the_search(
    client, test_store_id, with_voided_whole_ticket,
):
    """The tab counts, the tab's own count and its money come from one
    pass over the search, so they agree with each other."""
    h = _admin(client, test_store_id)
    body = _list(client, h, q="coffee").json()
    assert body["total"] == 1
    assert body["kind_counts"]["all"] == 1
    assert body["kind_counts"]["voided_items"] == 1
    assert body["total_grand"] == pytest.approx(12.00)

    voids = _list(client, h, kind="void").json()
    assert (voids["total"], voids["total_grand"]) == (1, 0)
    assert voids["kind_counts"]["all"] == 3
