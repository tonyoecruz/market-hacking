"""Point-in-time history primitives. No synthetic availability dates."""
from dataclasses import dataclass
from datetime import date
from collections import defaultdict
import re

@dataclass(frozen=True)
class Filing:
    entity: str
    reference: date
    delivered: date
    version: int
    digest: str
    fields: tuple

def snapshot(filings,cutoff):
    """Choose latest reference and then latest delivered version known by cutoff.
    Only exact, source-linked document versions are accepted; conflicts quarantine entity.
    """
    if type(cutoff) is not date: raise ValueError("cutoff must be date")
    by_entity=defaultdict(list)
    for f in filings:
        if not (f.entity and type(f.reference) is date and type(f.delivered) is date and
                f.reference<=f.delivered<=cutoff and f.version>=1 and re.fullmatch(r"[0-9a-f]{64}",f.digest)):
            continue
        by_entity[f.entity].append(f)
    selected={}
    for entity,rows in by_entity.items():
        key=max((r.reference,r.version,r.delivered) for r in rows)
        latest=[r for r in rows if (r.reference,r.version,r.delivered)==key]
        # Same version with conflicting document or metric contents: reject, never guess.
        if len(set((r.digest,r.fields) for r in latest))!=1: continue
        if any(r.reference==key[0] and r.version==key[1] and
               (r.digest,r.fields)!=(latest[0].digest,latest[0].fields) for r in rows):
            continue
        selected[entity]=latest[0]
    return selected

def total_return_factor(start_price,end_price,units_after=1.,cash_per_initial_unit=0.):
    """Single holding interval with explicitly verified split multiplier and cash.
    Cash not reinvested within interval; chaining implies boundary reinvestment.
    Cannot infer corporate actions from price gaps. Zero terminal value allowed.
    """
    import math
    values=(start_price,end_price,units_after,cash_per_initial_unit)
    if not all(isinstance(x,(float,int)) and not isinstance(x,bool) and math.isfinite(x) for x in values):
        raise ValueError("Invalid inputs")
    if start_price<=0 or min(end_price,units_after,cash_per_initial_unit)<0:
        raise ValueError("Invalid price or event")
    result=(end_price*units_after+cash_per_initial_unit)/start_price
    if not math.isfinite(result): raise ValueError("Nonfinite total return")
    return result
