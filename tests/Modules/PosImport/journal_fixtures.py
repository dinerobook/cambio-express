"""Reading a register's journal file in a test."""
from api.Modules.PosImport.Services.naxml import PjrEvent, parse_pjr_events


def parse_pjr(data: bytes | str) -> PjrEvent:
    """The one event of a PJR*.xml file."""
    [event] = parse_pjr_events(data)
    return event


def counted(events: list[PjrEvent]) -> int:
    """How many of them the day's sales count."""
    return sum(e.counts_toward_sales and not e.superseded for e in events)
