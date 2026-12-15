"""Provider-independent, research-only total return factors.

Cash distributions are per pre-event share; split ratio is new shares per old
share. Every interval requires affirmative coverage, including zero-event days.
"""
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

@dataclass(frozen=True)
class DailyObservation:
    day: date
    close: Decimal
    cash: Decimal
    split: Decimal
    complete: bool
    currency: str

def daily_factors(rows, expected_sessions, currency):
    rows = list(rows)
    sessions = list(expected_sessions)
    if len(sessions) < 2 or sessions != sorted(set(sessions)):
        raise ValueError("Invalid session calendar")
    if [r.day for r in rows] != sessions:
        raise ValueError("Incomplete or duplicate sessions")
    if currency not in ("BRL", "USD"):
        raise ValueError("Unsupported currency")
    for r in rows:
        if r.complete is not True or r.currency != currency:
            raise ValueError("Unverified coverage or mixed currency")
        if not all(isinstance(v, Decimal) and v.is_finite() for v in (r.close,r.cash,r.split)):
            raise ValueError("Invalid numeric observation")
        if r.close <= 0 or r.cash < 0 or r.split <= 0:
            raise ValueError("Invalid event or price")
    return {b.day: (b.close*b.split+b.cash)/a.close for a,b in zip(rows,rows[1:])}

def compound(factors):
    result = Decimal(1)
    if not factors:
        raise ValueError("Empty return interval")
    for f in factors:
        if not isinstance(f, Decimal) or not f.is_finite() or f <= 0:
            raise ValueError("Invalid return factor")
        result *= f
    return result
