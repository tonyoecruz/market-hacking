import unittest
import pandas as pd
import numpy as np
from routes.engines.ai_strategy import apply_ai_strategy
from routes.engines.spreadsheet_engine import apply_spreadsheet_mode
from routes.engines.teorico_engine import apply_teorico_mode
from routes.engines.fiis_engine import apply_fiis_strategy
from routes.engines.etfs_engine import apply_etfs_strategy

def stock_rows():
    return pd.DataFrame([dict(ticker=f"T{i:03d}3",market="BR",setor="Industrial",price=20-i/2,
        lpa=1+i/10,vpa=10+i/2,roic=.08+i/100,ev_ebit=20-i,
        margem_liquida=.05+i/100,cagr_lucros=.03+i/100,cagr_receitas=.02+i/100,
        div_pat=1.5-i/10,liq_corrente=1+i/10,dy=.04+i/300,liquidezmediadiaria=1000000)
        for i in range(15)])
def fii_rows():
    return pd.DataFrame([dict(ticker=f"F{i:03d}11",market="BR",price=100,pvp=.85,dy=.08+i*.003,
         liquidezmediadiaria=1e6+i*10000) for i in range(15)])
class AIModelTests(unittest.TestCase):
    def test_stocks_top10_deterministic_and_recomputed(self):
        d=stock_rows()
        r,score,notes,n=apply_ai_strategy(d,"stocks")
        self.assertEqual(n,15);self.assertEqual(len(r),10)
        self.assertEqual(r.iloc[0].ticker,"T0143")
        self.assertTrue(r.ai_score.is_monotonic_decreasing)
        self.assertTrue(r.ai_score.between(0,100).all())
        self.assertAlmostEqual(r.iloc[0].ai_pl,r.iloc[0].price/r.iloc[0].lpa)
        self.assertEqual(r.ticker.tolist(),apply_ai_strategy(d.sample(frac=1,random_state=7),"stocks")[0].ticker.tolist())
        self.assertEqual(apply_spreadsheet_mode(d,"estrategia_ia")[0].ticker.tolist(),r.ticker.tolist())
        self.assertEqual(apply_teorico_mode(d,"estrategia_ia")[0].ticker.tolist(),r.ticker.tolist())
    def test_exclude_invalid_and_incomparable(self):
        d=stock_rows()
        d.loc[0,"lpa"]=-1;d.loc[1,"market"]="US";d.loc[2,"setor"]="Bancos"
        d.loc[3,"liquidezmediadiaria"]=1;d.loc[4,"ev_ebit"]=np.inf
        d=pd.concat([d,d.iloc[[5]]],ignore_index=True)
        r,_,_,n=apply_ai_strategy(d,"stocks")
        self.assertEqual(n,9)
        self.assertFalse(set(r.ticker)&{f"T{i:03d}3" for i in range(6)})
    def test_fii_yield_trap(self):
        d=fii_rows()
        d.loc[0,"dy"]=.20;d.loc[1,"dy"]=.1;d.loc[2,"pvp"]=.1
        r,_,notes,_=apply_ai_strategy(d,"fiis")
        self.assertEqual(len(r),10);self.assertTrue(r.ai_score.is_monotonic_decreasing)
        self.assertNotIn("F00011",r.ticker.tolist())
        self.assertNotIn("F00211",r.ticker.tolist())
        self.assertTrue((r.ai_safety==0).all())
        self.assertLessEqual(r.ai_score.max(),72)
        self.assertEqual(apply_fiis_strategy(d,"estrategia_ia")[0].ticker.tolist(),r.ticker.tolist())
    def test_etfs_fail_closed_and_compare(self):
        d=fii_rows()
        self.assertTrue(apply_etfs_strategy(d,"estrategia_ia")[0].empty)
        d=d.assign(taxa_admin=.002,patrimonio_liquido=1e8,retorno_12m=.12,volatilidade=.2,
                   asset_class="equity",metrics_verified=True,is_leveraged=False)
        d.loc[0,"metrics_verified"]=False;d.loc[1,"is_leveraged"]=True
        d.loc[2,"volatilidade"]=0
        r,_,_,n=apply_ai_strategy(d,"etfs",1)
        self.assertEqual(n,12);self.assertEqual(len(r),10)
        self.assertFalse(set(r.ticker)&{"F00011","F00111","F00211"})
        self.assertTrue(r.ai_score.is_monotonic_decreasing)
    def test_no_data(self):
        for kind in ("stocks","fiis","etfs"):
            r,_,notes,n=apply_ai_strategy(pd.DataFrame(),kind)
            self.assertEqual(n,0);self.assertTrue(r.empty);self.assertTrue(notes)
if __name__=="__main__":unittest.main()
