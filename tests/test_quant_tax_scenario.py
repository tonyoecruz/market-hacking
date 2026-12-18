import unittest
from modules.quant_tax_scenario import replay,tax_due
from modules.quant_comparison import simulate,metrics

class TaxTests(unittest.TestCase):
    def test_rates_losses_and_exemption(self):
        self.assertEqual(tax_due(10,0,"stocks"),(1.5,0))
        self.assertEqual(tax_due(10,0,"fiis"),(2.,0))
        self.assertEqual(tax_due(10,0,"etfs"),(1.5,0))
        self.assertEqual(tax_due(10,0,"stocks",True),(0.,0))
        self.assertEqual(tax_due(-5,0,"stocks"),(0.,5))
        self.assertEqual(tax_due(10,5,"stocks"),(.75,0))
        with self.assertRaises(ValueError):tax_due(10,0,"fiis",True)
    def test_tax_reserved_only_on_sale(self):
        m=[{"prices":{"A":100,"B":100}},{"prices":{"A":200,"B":100}},{"prices":{"A":200,"B":100}}]
        orders=[{"A":1.},{"B":1.}]
        r=replay(m,orders,0,"stocks")
        self.assertEqual(r["taxes"],[0.,.15])
        self.assertAlmostEqual(r["factors"][0]*r["factors"][1],1.85)
        self.assertAlmostEqual(replay(m,orders,0,"fiis")["factors"][1],.9)
        self.assertEqual(replay(m,orders,0,"stocks",True)["tax_paid_pct_initial"],0.)
        self.assertEqual(replay(m,[{"A":1.},None],0,"stocks")["tax_paid_pct_initial"],0.)
    def test_fee_basis_and_loss_carry(self):
        m=[{"prices":{"A":100,"B":100,"C":100}},{"prices":{"A":50,"B":100,"C":100}},{"prices":{"B":200,"C":100}},{"prices":{"C":100}}]
        r=replay(m,[{"A":1.},{"B":1.},{"C":1.}],.0013,"stocks")
        self.assertEqual(r["tax_paid_pct_initial"],0.)
    def test_exempt_matches_primary_retain(self):
        a=[f"A{i}" for i in range(10)];b=a[1:]+["B0"]
        m=[{"month":"2025-01","prices":dict.fromkeys(a+["B0"],100)},
           {"month":"2025-02","prices":dict.fromkeys(a+["B0"],120)},
           {"month":"2025-03","prices":dict.fromkeys(a+["B0"],130)}]
        path=simulate({"2025-01":a,"2025-02":b},m,1,"retain",.0013)
        r=replay(m,path["orders"],.0013,"stocks",True)
        for x,y in zip(path["factors"],r["factors"]):self.assertAlmostEqual(x,y)
    def test_missing_quote(self):
        r=replay([{"prices":{"A":1}},{"prices":{}}],[{"A":1.}],0,"etfs")
        self.assertIsNone(r["factors"][0])

if __name__=="__main__":unittest.main()
