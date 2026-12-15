"""Research-only identity resolver; never infer a ticker from fund name."""
from dataclasses import dataclass
from datetime import date
import re

@dataclass(frozen=True)
class Identity:
    series_id: str
    class_id: str
    ticker: str
    valid_from: date
    valid_to: date | None
    available_on: date
    evidence_digest: str

def resolve(series_id, class_id, as_of, mappings):
    if class_id is None:
        return None
    matches=[]
    for m in mappings:
        if (m.series_id,m.class_id)!=(series_id,class_id):
            continue
        if not re.fullmatch(r"S[0-9]+",m.series_id) or not re.fullmatch(r"C[0-9]+",m.class_id):
            raise ValueError("Invalid SEC identifier")
        if not re.fullmatch(r"[A-Z][A-Z0-9.-]{0,14}",m.ticker):
            raise ValueError("Invalid ticker")
        if not re.fullmatch(r"[0-9a-f]{64}",m.evidence_digest):
            raise ValueError("Missing identity evidence")
        if m.valid_to is not None and m.valid_to<m.valid_from:
            raise ValueError("Invalid validity interval")
        if m.available_on<=as_of and m.valid_from<=as_of and (m.valid_to is None or as_of<=m.valid_to):
            matches.append(m)
    if len(matches)>1:
        raise ValueError("Ambiguous historical identity")
    return matches[0].ticker if matches else None
