"""A day close report sent more than once: the copy the register SENT
last counts, whichever arrives last (owner, 2026-12-28). The cases are
the rows of ``api/Modules/PosImport/SCENARIOS.md``."""
from datetime import date
from itertools import permutations

import pytest

from api.Modules.PosImport.Models import (
    PosJournalFile, PosMerchandiseCodeMovement, PosMiscSummaryMovement,
)
from api.Modules.PosImport.Services import stage_journal_file
from api.Modules.PosImport.Services.movement_ingest import sent_later
from tests._app import db, db_session
from tests.Modules.PosImport.movement_fixtures import (
    mcm, mcm_detail, movement_doc, msm,
)
from tests.Modules.PosImport.test_agent import (
    _admin, _agent_upload, _issue_key,
)

# One close, as the register names its copies: at the close itself and on
# the three nights after it.
AT_CLOSE = "MCM340251206235930000101.xml"
NIGHT_1 = "MCM340251207025816000907.xml"
NIGHT_2 = "MCM340251208025814001733.xml"
NIGHT_3 = "MCM340251209025818002987.xml"


def _mcm(amount: str, **kw: str) -> str:
    return movement_doc("MCM", mcm_detail("10", "SODA", "4", amount), **kw)


@pytest.fixture
def agent_key(client, test_store_id):
    return _issue_key(client, _admin(client, test_store_id))["key"]


def _held(**filters):
    """(file, cents) of every department row held."""
    with db_session():
        return sorted(
            (r.source_file, r.sales_amount_cents)
            for r in db.session.query(PosMerchandiseCodeMovement)
            .filter_by(**filters)
        )


def _file(name):
    with db_session():
        return db.session.query(PosJournalFile).filter_by(
            filename=name,
        ).one_or_none()


def test_the_copy_sent_later_takes_the_place(client, agent_key):
    _agent_upload(client, agent_key, AT_CLOSE, _mcm("400.00"))
    _agent_upload(client, agent_key, NIGHT_1, _mcm("410.00"))
    assert _held() == [(NIGHT_1, 41_000)]


def test_an_older_copy_arriving_late_changes_nothing(client, agent_key):
    _agent_upload(client, agent_key, NIGHT_1, _mcm("410.00"))
    body = _agent_upload(client, agent_key, AT_CLOSE, _mcm("400.00")).json()
    assert _held() == [(NIGHT_1, 41_000)]
    # The file itself is kept and read, like every file.
    assert body["staged"] is True and body["duplicate"] is False
    kept = _file(AT_CLOSE)
    assert (kept.event_kind, kept.parse_error, kept.business_date) == (
        "movement", "", date(2025, 12, 5),
    )
    # And again, after a restart of the program: still nothing.
    again = _agent_upload(client, agent_key, AT_CLOSE, _mcm("400.00")).json()
    assert again["duplicate"] is True
    assert _held() == [(NIGHT_1, 41_000)]


def test_any_order_ends_at_the_copy_sent_last(test_store_id):
    copies = {
        AT_CLOSE: "400.00", NIGHT_1: "405.00",
        NIGHT_2: "410.00", NIGHT_3: "407.50",
    }
    for order in permutations(copies):
        with db_session():
            for name in order:
                stage_journal_file(
                    db.session, test_store_id, filename=name,
                    content=_mcm(copies[name]).encode(),
                )
            rows = [
                (r.source_file, r.sales_amount_cents)
                for r in db.session.query(PosMerchandiseCodeMovement)
            ]
            assert rows == [(NIGHT_3, 40_750)], order
            db.session.rollback()


def test_the_number_decides_within_one_second(client, agent_key):
    later, earlier = (
        "MCM340251207025816000908.xml", "MCM340251207025816000907.xml",
    )
    _agent_upload(client, agent_key, later, _mcm("410.00"))
    _agent_upload(client, agent_key, earlier, _mcm("400.00"))
    assert _held() == [(later, 41_000)]


def test_a_number_that_starts_over_is_not_older(client, agent_key):
    new_register = "MCM340251207025816000002.xml"
    _agent_upload(client, agent_key, "MCM340251206235930987654.xml", _mcm("400.00"))
    _agent_upload(client, agent_key, new_register, _mcm("410.00"))
    assert _held() == [(new_register, 41_000)]
    # A longer number is higher, not compared as text.
    assert sent_later("MCM3402512070258161000000.xml", "MCM340251207025816999999.xml")


def test_deleting_the_newer_file_does_not_let_the_older_in(
    client, test_store_id, agent_key,
):
    from api.Modules.Developer.Services import delete_files

    _agent_upload(client, agent_key, NIGHT_1, _mcm("410.00"))
    # The next day's close: the day above is no longer the open one.
    _agent_upload(client, agent_key, "MCM340251207235930001500.xml", _mcm(
        "20.00", business_date="2025-12-06", end_date="2025-12-07",
    ))
    with db_session():
        gone = delete_files(
            db.session, test_store_id, date(2025, 12, 5), date(2025, 12, 5),
        )
        assert gone.reports == 1
        db.session.commit()
    assert _file(NIGHT_1) is None
    _agent_upload(client, agent_key, AT_CLOSE, _mcm("400.00"))
    assert _held(business_date=date(2025, 12, 5)) == [(NIGHT_1, 41_000)]


def test_a_cut_off_file_sent_again_whole_is_still_the_older(client, agent_key):
    whole = _mcm("400.00")
    _agent_upload(client, agent_key, AT_CLOSE, whole[: len(whole) // 2])
    assert _file(AT_CLOSE).parse_error != "" and _held() == []
    _agent_upload(client, agent_key, NIGHT_1, _mcm("410.00"))
    _agent_upload(client, agent_key, AT_CLOSE, whole)
    assert _file(AT_CLOSE).parse_error == ""
    assert _held() == [(NIGHT_1, 41_000)]


def test_an_unreadable_newer_copy_stops_nothing(client, agent_key):
    whole = _mcm("410.00")
    _agent_upload(client, agent_key, NIGHT_1, whole[: len(whole) // 2])
    _agent_upload(client, agent_key, AT_CLOSE, _mcm("400.00"))
    assert _held() == [(AT_CLOSE, 40_000)]


def test_an_older_copy_with_another_end_dates_nothing(test_store_id):
    """A copy of a period still open, written at noon: it changes no
    figure, and a booked day is not booked again for it."""
    with db_session():
        first = stage_journal_file(
            db.session, test_store_id, filename=NIGHT_1,
            content=_mcm("410.00").encode(),
        )
        assert first.redate_day == date(2025, 12, 5)
        late = stage_journal_file(
            db.session, test_store_id, filename="MCM340251206120000000050.xml",
            content=_mcm("150.00", end_time="12:00:00").encode(),
        )
        assert late.duplicate is False and late.redate_day is None
        rows = db.session.query(PosMerchandiseCodeMovement).all()
        assert [(r.source_file, str(r.end_time)) for r in rows] == [
            (NIGHT_1, "23:59:18"),
        ]


def test_another_report_is_never_an_older_copy(client, agent_key):
    _agent_upload(client, agent_key, NIGHT_1, _mcm("410.00"))
    shift = "MCM340251206140000000060.xml"
    second_close = "MCM340251206150000000070.xml"
    _agent_upload(client, agent_key, shift, _mcm("150.00", secondary_period="1"))
    _agent_upload(client, agent_key, second_close, _mcm("90.00", begin_time="14:00:00"))
    summary = "MSM340251206235931000102.xml"
    _agent_upload(client, agent_key, summary, msm())
    assert _held() == [
        (shift, 15_000), (second_close, 9_000), (NIGHT_1, 41_000),
    ]
    with db_session():
        assert {
            r.source_file for r in db.session.query(PosMiscSummaryMovement)
        } == {summary}


def test_each_store_has_its_own_copies(client, test_store_id):
    from api.Modules.Tenancy.Models import Store

    with db_session():
        store = Store(name="Other", slug="other-copies", email="o@test.com",
                      plan="trial")
        db.session.add(store)
        db.session.commit()
        other = store.id
        stage_journal_file(
            db.session, test_store_id, filename=NIGHT_1,
            content=_mcm("410.00").encode(),
        )
        stage_journal_file(
            db.session, other, filename=AT_CLOSE,
            content=_mcm("77.00").encode(),
        )
        db.session.commit()
    assert _held(store_id=test_store_id) == [(NIGHT_1, 41_000)]
    assert _held(store_id=other) == [(AT_CLOSE, 7_700)]


def test_a_name_without_a_time_counts_as_it_arrives(client, agent_key):
    _agent_upload(client, agent_key, NIGHT_1, _mcm("410.00"))
    _agent_upload(client, agent_key, "monday.xml", _mcm("400.00"))
    assert _held() == [("monday.xml", 40_000)]
    _agent_upload(client, agent_key, AT_CLOSE, _mcm("405.00"))
    assert _held() == [(AT_CLOSE, 40_500)]


@pytest.mark.parametrize("name", [
    "MCM.xml", "MCM340.xml", "MCM340251207025816.xml",  # no number
    "MCM340251307025816000907.xml",                     # no such month
    "MCM340251207256016000907.xml",                     # no such hour
    "copy of MCM340251207025816000907.xml",
    "MCM340251207025816000907.xml.bak",
    "MCM340²51207025816000907.xml",
])
def test_a_name_that_is_not_the_registers_is_no_time(name):
    assert not sent_later(name, AT_CLOSE)
    assert not sent_later(AT_CLOSE, name)


def test_the_names_letters_may_be_small():
    assert sent_later(NIGHT_1.lower(), AT_CLOSE)
    assert not sent_later(AT_CLOSE, NIGHT_1.lower())
    assert not sent_later(NIGHT_1.lower(), NIGHT_1)


def test_the_daily_book_stays_at_the_newer_copy(client, test_store_id):
    """The register's figures stand in the day's boxes; an older copy
    of the department report comes in and the sheet does not move."""
    from api.Modules.PosImport.Services.agent import fill_daily_book
    from api.Modules.StoreBook.Services import find_entry, get_cents
    from api.Modules.StoreBook.Services.register_day import register_day
    from tests.Modules.StoreBook.test_register_day import (
        DAY, DEPARTMENTS, _flag_on, _header, _line, _seed_reports,
        _setup_departments,
    )

    # The period of the reports seeded below.
    period = {
        key: value.isoformat() for key, value in _header(0, 0).items()
        if key.startswith(("business_", "begin_", "end_"))
    }

    def departments(change: int) -> bytes:
        body = "".join(
            mcm_detail(
                number, name, str(qty),
                f"{(cents + (change if number == '36' else 0)) / 100:.2f}",
            )
            for number, (name, _kind, cents, qty) in DEPARTMENTS.items()
            if cents is not None
        )
        # The fixture's promotion would come off every department.
        body = body.replace(">-.99<", ">0<")
        return movement_doc("MCM", body, **period).encode()

    def send(name: str, change: int) -> None:
        fill_daily_book(db.session, test_store_id, stage_journal_file(
            db.session, test_store_id, filename=name,
            content=departments(change),
        ))
        db.session.flush()

    with db_session():
        _flag_on(test_store_id)
        _setup_departments(test_store_id)
        _seed_reports(test_store_id, families=("TLM", "MSM", "FGM"))
        db.session.commit()
        send("MCM340260915030000000907.xml", 1_000)
        entry = find_entry(db.session, test_store_id, DAY)
        assert entry is not None
        line = _line(test_store_id, DEPARTMENTS["36"][1])
        newer = get_cents(entry, line)
        assert newer == DEPARTMENTS["36"][2] + 1_000
        send("MCM340260914235930000101.xml", 0)
        db.session.refresh(entry)
        assert get_cents(entry, line) == newer
        assert register_day(
            db.session, test_store_id, DAY,
        ).values[line] == newer


