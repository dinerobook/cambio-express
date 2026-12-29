"""Fuel — the gas station's fuel book (Retail).

One row per fuel grade per day: what the pumps sold (the register's
fuel report, FGM), what the company delivered and the closing stick
reading (typed), and from those the book inventory and the day's
over / short in gallons. A blended grade (Plus) has no tank: its
gallons come out of the tanks it is mixed from.

On in every Retail store unless its ``fuel_book`` switch is off. Rules:
``api/Modules/Fuel/CLAUDE.md``.
"""
