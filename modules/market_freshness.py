"""Public market freshness derived only from already-published asset records."""
from sqlalchemy import text

def public_freshness(engine, asset_type):
    if asset_type not in ("stocks","fiis","etfs"):
        raise ValueError("Unknown asset type")
    with engine.connect() as c:
        rows=c.execute(text(f"""SELECT market, count(*) AS total,
            count(price_as_of) AS dated, min(price_as_of) AS oldest,
            max(price_as_of) AS newest, count(*) FILTER(
            WHERE price_as_of >= now()-interval '60 minutes'
            AND price_as_of <= now()) AS recent
            FROM public.{asset_type} GROUP BY market ORDER BY market""")).mappings().all()
    return [dict(r,oldest=r["oldest"].isoformat() if r["oldest"] else None,
                 newest=r["newest"].isoformat() if r["newest"] else None) for r in rows]
