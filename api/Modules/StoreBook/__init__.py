"""StoreBook — the Store Daily Book.

One sheet per store per business day for c-store / gas-station
operators, the counterpart to the MSB Daily Book. Replaces the
per-register "Day close" page as the daily workflow (owner directive
2026-08-31).

The page is two columns that must balance:

    In    what the store took in (stored as ``sales``)
    Out   how it was paid, and what went back out (``tenders``)

``over_short`` is the whole point of the sheet: Out minus In.
Everything else exists to make that number explainable.

Values arriving from the POS keep their original alongside the
operator's edit (``StoreDailyEntryOriginal``), so correcting a
figure never destroys what the register actually reported.
"""
