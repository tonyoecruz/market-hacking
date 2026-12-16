"""Price-only portfolio performance, based on dated positions and actual closes.
New capital is excluded by valuing prior-session holdings at both closes.
No synthetic history, no dividend or FX assumptions, no forward filling.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from sqlalchemy import text

SCHEMA="scope3_market_internal"

def series(events, prices, rates, names, selected=None):
    days=sorted(rates)
    events=sorted(events,key=lambda e:(e["effective_date"],e["id"]))
    held={}
    index={}
    points=defaultdict(dict)
    cdi=Decimal(1)
    cdi_start=False
    pos=0
    prior=None
    for day in days:
        groups=defaultdict(list)
        for (wid,ticker),(qty,kind) in held.items():
            if qty>0 and (selected is None or wid in selected):
                key=kind if selected is not None and len(selected)==1 else str(wid)
                groups[key].append((ticker,qty))
        if prior is not None:
            for key,positions in groups.items():
                valid=all(prices.get((ticker,prior)) and prices.get((ticker,day)) for ticker,_ in positions)
                if not valid:
                    points[key][day]=None
                    # Once a link is missing do not fabricate a continuous return.
                    if key in index:index[key]=None
                    continue
                a=sum(q*prices[(t,prior)] for t,q in positions)
                b=sum(q*prices[(t,day)] for t,q in positions)
                if a<=0:continue
                if key not in index:
                    index[key]=Decimal(1)
                    points[key][prior]=0.0
                if index[key] is not None:
                    index[key]*=b/a
                    points[key][day]=round(float((index[key]-1)*100),6)
        while pos<len(events) and events[pos]["effective_date"]<=day:
            e=events[pos];pos+=1
            held[(e["wallet_id"],e["ticker"])]=(e["quantity"],e["kind"])
        if any(v is not None for vals in points.values() for v in vals.values()):
            if not cdi_start:
                cdi_start=True
                points["CDI"][prior or day]=0.0
            cdi*=1+rates[day]/100
            points["CDI"][day]=round(float((cdi-1)*100),6)
        prior=day
    labels=sorted({d for v in points.values() for d in v})
    return {"dates":[d.isoformat() for d in labels],
            "series":[{"name":names.get(k,k),"values":[v.get(d) for d in labels]} for k,v in points.items()],
            "method":"Retorno encadeado de preços das posições do pregão anterior, sem dividendos, impostos ou câmbio. CDI bruto. Lacunas não são preenchidas."}

def load(engine,uid,wallet_ids=None):
    with engine.connect() as c:
        wallets=c.execute(text("SELECT id,name FROM public.wallets WHERE user_id=:u"),{"u":uid}).mappings().all()
        ids={w["id"] for w in wallets}
        selected=ids.intersection(wallet_ids) if wallet_ids else None
        names={str(w["id"]):w["name"] for w in wallets}
        names.update(stocks="Ações",fiis="FIIs",etfs="ETFs",unknown="Sem classificação",CDI="CDI")
        events=c.execute(text(f"""WITH kinds AS (
          SELECT ticker,'stocks' kind,market FROM public.stocks UNION ALL
          SELECT ticker,'fiis',market FROM public.fiis UNION ALL
          SELECT ticker,'etfs',market FROM public.etfs),
          identity AS (SELECT ticker,min(kind) kind FROM kinds GROUP BY ticker HAVING count(*)=1 AND min(market)='BR')
          SELECT e.id,e.wallet_id,e.ticker,e.quantity,e.effective_date,coalesce(i.kind,'unknown') kind
          FROM {SCHEMA}.wallet_position_events e JOIN public.wallets w ON w.id=e.wallet_id
          LEFT JOIN identity i ON i.ticker=e.ticker WHERE w.user_id=:u ORDER BY e.effective_date,e.id"""),{"u":uid}).mappings().all()
        if not events:return {"dates":[],"series":[],"method":"Adicione ativos para iniciar a série."}
        first=min(e["effective_date"] for e in events)
        price_rows=c.execute(text(f"""SELECT p.ticker,p.trading_date,p.close FROM {SCHEMA}.wallet_price_history p
          WHERE p.trading_date>=:first AND EXISTS(SELECT 1 FROM {SCHEMA}.wallet_position_events e
          JOIN public.wallets w ON w.id=e.wallet_id WHERE w.user_id=:u AND e.ticker=p.ticker)"""),{"first":first,"u":uid}).mappings()
        prices={(r["ticker"],r["trading_date"]):r["close"] for r in price_rows}
        rates={r["observation_date"]:r["value"] for r in c.execute(text(f"""SELECT observation_date,value FROM {SCHEMA}.financial_reference_rates
          WHERE series='SGS12' AND unit='percent_daily' AND observation_date>=:first ORDER BY observation_date"""),{"first":first}).mappings()}
        # Never mix unverified currencies or ambiguous identity in a BR return.
        for e in events:
            if e["kind"]=="unknown":
                for k in list(prices):
                    if k[0]==e["ticker"]:prices.pop(k)
        return series(events,prices,rates,names,selected)

def refresh_cdi(engine):
    from datetime import datetime,timedelta
    from zoneinfo import ZoneInfo
    from modules.financial_reference_rates import collect
    today=datetime.now(ZoneInfo("America/Sao_Paulo")).date()
    with engine.connect() as c:
        last=c.execute(text(f"SELECT max(observation_date) FROM {SCHEMA}.financial_reference_rates WHERE series='SGS12'")).scalar()
    start=max(today-timedelta(days=30),last+timedelta(days=1)) if last else today-timedelta(days=30)
    if start>today:return
    rows=collect("SGS12",start,today)
    with engine.begin() as c:
        c.execute(text(f"""INSERT INTO {SCHEMA}.financial_reference_rates(series,observation_date,value,unit,source_digest)
            VALUES(:series,:observation_date,:value,:unit,:source_digest) ON CONFLICT DO NOTHING"""),rows)

def import_held_history(engine,ticker,payload,digest,today):
    with engine.begin() as c:
        first=c.execute(text(f"SELECT min(effective_date) FROM {SCHEMA}.wallet_position_events WHERE ticker=:t AND quantity>0"),{"t":ticker}).scalar()
        if not first:return
        rows=[]
        for row in payload.get("prices",[]):
            d=date.fromisoformat(row["trade_date"])
            if first<=d<=today:
                p=Decimal(str(row["close"]))
                if p.is_finite() and p>0:
                    rows.append({"t":ticker,"d":d,"p":p,"sha":digest})
        if rows:
            c.execute(text(f"""INSERT INTO {SCHEMA}.wallet_price_history(ticker,trading_date,close,source_digest)
                VALUES(:t,:d,:p,:sha) ON CONFLICT(ticker,trading_date) DO NOTHING"""),rows)
