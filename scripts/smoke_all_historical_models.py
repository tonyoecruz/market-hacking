"""Synthetic end-to-end dispatch check. Not investment performance evidence."""
from datetime import date
import pandas as pd
from routes.engines.historical_strategy_runner import run_comparison,registry

dates=[date(2025+(11+i)//12,(11+i)%12+1,13) for i in range(13)]
digest="b"*64
for kind in ("stocks","fiis","etfs"):
    frames={}
    for d in dates:
        rows=[]
        for i in range(15):
            rows.append(dict(asset_id=f"FIXTURE{i:02d}",ticker=f"TEST{i:02d}",market="BR",
                available_on=d,evidence_digest=digest,data_verified=True,price=10+i*.1,
                liquidezmediadiaria=2000000+i*100000,pl=8+i*.1,pvp=.75+i*.005,
                lpa=(10+i*.1)/(8+i*.1),vpa=(10+i*.1)/(.75+i*.005),
                roic=.12+i*.003,ev_ebit=6+i*.1,ev_ebitda=5+i*.1,margem_liquida=.15+i*.002,
                cagr_lucros=.10+i*.002,cagr_receitas=.08+i*.002,div_pat=.2+i*.005,
                liq_corrente=2+i*.05,dy=.08+i*.001,setor="Industrial",payout=.5,
                div_liq_ebitda=1,roe=.15+i*.002,valor_mercado=1e9+i*1e7,queda_maximo=-.1-i*.005,
                vacancia=.05,qtd_imoveis=8,segmento="logistica",taxa_admin=.003+i*.0001,
                patrimonio_liquido=1e8+i*1e7,retorno_12m=.2+i*.002,volatilidade=.15+i*.002,
                risk_free_12m=.12,asset_class="equity",metrics_verified=True,is_leveraged=False))
        frames[d]=pd.DataFrame(rows)
    factors=[{f"FIXTURE{i:02d}":1.01+i*.001 for i in range(15)} for _ in range(12)]
    result=run_comparison(kind,dates,frames,factors,[1.005]*12,version="55429b7267cfc038be294f7dc75691816eb5feda",
                          evidence_digest=digest,benchmark_id="SYNTHETIC_ONLY")
    count=len(registry(kind))
    assert result["complete"],(kind,result["blocked"])
    assert len(result["ranking"])==count==len(result["dynamic"])
    assert all(len(x["monthly"])==12 and len(x["initial_ids"])==10 for x in result["ranking"])
    assert not result["publication_allowed"]
    print("ALL_MODELS_PASS",kind,count,"both modes, twelve intervals, synthetic only",flush=True)
