"""
Fixed Income (Renda Fixa) Analysis Module
Analyzes and ranks Fixed Income opportunities across all SCOPE3 strategy profiles:
  - Reserva de Emergência (Pós-fixado CDI / Tesouro Selic com liquidez diária)
  - Ganho Real (IPCA+ longo prazo > 3 anos)
  - Trava de Preço (Pré-fixado 1–5 anos)
  - Duelo Tributário (Equivalência Gross-Up entre tributados e isentos de IR)
"""
from datetime import date, timedelta
import logging
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

_EXEMPT_PRODUCT_TYPES = {
    "LCI",
    "LCA",
    "CRI",
    "CRA",
    "DEB. INCENTIVADA",
    "DEBÊNTURE INCENTIVADA",
    "DEBENTURE INCENTIVADA",
    "LCD",
}


class FixedIncomeManager:
    """
    Manages Fixed Income catalog, normalization, and risk-adjusted scoring.
    """

    @staticmethod
    def get_top_opportunities(reference_date: Optional[date] = None) -> List[Dict]:
        """
        Returns a structured catalog of Fixed Income opportunities covering
        all 4 Renda Fixa strategies with dynamic future maturities anchored
        to `reference_date` (defaults to today) so maturities never decay.
        """
        ref = reference_date or date.today()

        def _mat(days_ahead: int) -> str:
            return (ref + timedelta(days=days_ahead)).isoformat()

        # ⚠️ BLACKLIST REGULATÓRIA — NUNCA incluir instituições liquidadas (ex.: Banco Master).
        # Emissores menores de risco elevado (score 4) são incluídos apenas para filtragem
        # explícita via toggle "Alto Risco" (ocultos por padrão pelo risk_checker).
        opportunities = [
            # ── 1. Liquidez Diária / Reserva de Emergência (Pós-fixado CDI & Selic) ──
            {
                "type": "CDB",
                "issuer": "Banco Sofisa",
                "rate_type": "Pós-fixado",
                "rate_val": 110.0,
                "maturity": _mat(730),
                "min_investment": 1.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "Diária",
            },
            {
                "type": "CDB",
                "issuer": "Banco Daycoval",
                "rate_type": "Pós-fixado",
                "rate_val": 107.0,
                "maturity": _mat(730),
                "min_investment": 1000.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "Diária",
            },
            {
                "type": "CDB",
                "issuer": "PagBank",
                "rate_type": "Pós-fixado",
                "rate_val": 105.0,
                "maturity": _mat(730),
                "min_investment": 1.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "Diária",
            },
            {
                "type": "CDB",
                "issuer": "Banco Inter",
                "rate_type": "Pós-fixado",
                "rate_val": 102.0,
                "maturity": _mat(1095),
                "min_investment": 1.00,
                "risk_score": 1,
                "safety_rating": "FGC Garantido",
                "liquidity": "Diária",
            },
            {
                "type": "CDB",
                "issuer": "Itaú Unibanco",
                "rate_type": "Pós-fixado",
                "rate_val": 100.0,
                "maturity": _mat(1095),
                "min_investment": 1.00,
                "risk_score": 1,
                "safety_rating": "FGC Garantido",
                "liquidity": "Diária",
            },
            {
                "type": "Tesouro Selic",
                "issuer": "Tesouro Nacional",
                "rate_type": "Pós-fixado",
                "rate_val": 100.0,
                "maturity": _mat(1460),
                "min_investment": 150.00,
                "risk_score": 1,
                "safety_rating": "Tesouro Soberano",
                "liquidity": "D+1 (Diária)",
            },
            {
                "type": "CDB",
                "issuer": "Banco Arbi",
                "rate_type": "Pós-fixado",
                "rate_val": 113.0,
                "maturity": _mat(730),
                "min_investment": 500.00,
                "risk_score": 4,
                "safety_rating": "FGC Garantido",
                "liquidity": "Diária",
            },
            # ── 2. Pós-fixado Prazo Fechado & Isentos (% CDI — Duelo Tributário) ──
            {
                "type": "CDB",
                "issuer": "Banco Pine",
                "rate_type": "Pós-fixado",
                "rate_val": 119.0,
                "maturity": _mat(760),
                "min_investment": 1000.00,
                "risk_score": 3,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "CDB",
                "issuer": "BTG Pactual",
                "rate_type": "Pós-fixado",
                "rate_val": 116.0,
                "maturity": _mat(540),
                "min_investment": 1000.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "LCA",
                "issuer": "Banco ABC",
                "rate_type": "Isento",
                "rate_val": 96.0,
                "maturity": _mat(540),
                "min_investment": 1000.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "Após 270 dias",
            },
            {
                "type": "LCI",
                "issuer": "Bradesco",
                "rate_type": "Isento",
                "rate_val": 93.0,
                "maturity": _mat(300),
                "min_investment": 500.00,
                "risk_score": 1,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "LCI",
                "issuer": "Banco Inter",
                "rate_type": "Isento",
                "rate_val": 92.0,
                "maturity": _mat(450),
                "min_investment": 50.00,
                "risk_score": 1,
                "safety_rating": "FGC Garantido",
                "liquidity": "Após 360 dias",
            },
            {
                "type": "LCI",
                "issuer": "Caixa Econômica",
                "rate_type": "Isento",
                "rate_val": 91.0,
                "maturity": _mat(760),
                "min_investment": 500.00,
                "risk_score": 1,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            # ── 3. Ganho Real Longo Prazo (IPCA+ com vencimento > 3 anos) ──
            {
                "type": "CRI",
                "issuer": "Kinea Securitizadora",
                "rate_type": "IPCA+",
                "rate_val": 7.4,
                "maturity": _mat(1825),
                "min_investment": 1000.00,
                "risk_score": 3,
                "safety_rating": "Crédito Privado (Sem FGC)",
                "liquidity": "Mercado Secundário",
            },
            {
                "type": "CRA",
                "issuer": "Ecoagro Securitizadora",
                "rate_type": "IPCA+",
                "rate_val": 7.2,
                "maturity": _mat(1825),
                "min_investment": 1000.00,
                "risk_score": 3,
                "safety_rating": "Crédito Privado (Sem FGC)",
                "liquidity": "Mercado Secundário",
            },
            {
                "type": "CDB",
                "issuer": "BTG Pactual",
                "rate_type": "IPCA+",
                "rate_val": 7.1,
                "maturity": _mat(1460),
                "min_investment": 1000.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "Tesouro IPCA+",
                "issuer": "Tesouro Nacional",
                "rate_type": "IPCA+",
                "rate_val": 6.8,
                "maturity": _mat(2920),
                "min_investment": 50.00,
                "risk_score": 1,
                "safety_rating": "Tesouro Soberano",
                "liquidity": "D+1 (Marcação a Mercado)",
            },
            {
                "type": "LCA",
                "issuer": "Banco ABC",
                "rate_type": "IPCA+",
                "rate_val": 6.5,
                "maturity": _mat(1280),
                "min_investment": 1000.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "CDB",
                "issuer": "Banco Fibra",
                "rate_type": "IPCA+",
                "rate_val": 7.9,
                "maturity": _mat(1460),
                "min_investment": 1000.00,
                "risk_score": 4,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            # ── 4. Trava de Preço (Pré-fixado 1–5 anos) ──
            {
                "type": "CDB",
                "issuer": "Banco Pine",
                "rate_type": "Pré-fixado",
                "rate_val": 14.1,
                "maturity": _mat(1095),
                "min_investment": 1000.00,
                "risk_score": 3,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "CDB",
                "issuer": "C6 Bank",
                "rate_type": "Pré-fixado",
                "rate_val": 13.8,
                "maturity": _mat(910),
                "min_investment": 100.00,
                "risk_score": 2,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "Tesouro Prefixado",
                "issuer": "Tesouro Nacional",
                "rate_type": "Pré-fixado",
                "rate_val": 13.4,
                "maturity": _mat(1280),
                "min_investment": 40.00,
                "risk_score": 1,
                "safety_rating": "Tesouro Soberano",
                "liquidity": "D+1 (Marcação a Mercado)",
            },
            {
                "type": "LCI",
                "issuer": "Caixa Econômica",
                "rate_type": "Pré-fixado",
                "rate_val": 11.8,
                "maturity": _mat(730),
                "min_investment": 500.00,
                "risk_score": 1,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
            {
                "type": "CDB",
                "issuer": "Agibank",
                "rate_type": "Pré-fixado",
                "rate_val": 14.8,
                "maturity": _mat(1095),
                "min_investment": 500.00,
                "risk_score": 4,
                "safety_rating": "FGC Garantido",
                "liquidity": "No Vencimento",
            },
        ]

        # Normalize score on a comparable % CDI / risk scale
        for opp in opportunities:
            rate_val = float(opp["rate_val"])
            rate_type = str(opp.get("rate_type", ""))
            is_exempt = (
                opp.get("type", "").upper() in _EXEMPT_PRODUCT_TYPES
                or rate_type == "Isento"
            )

            if "IPCA" in rate_type.upper():
                # Approximate nominal % (IPCA ~ 4.5% + real spread) scaled to % CDI
                rate_norm = (4.5 + rate_val) * 8.5
            elif "PRÉ" in rate_type.upper() or "PRE" in rate_type.upper():
                rate_norm = rate_val * 8.5
            else:
                rate_norm = rate_val

            if is_exempt:
                rate_norm *= 1.18

            opp["score"] = round(rate_norm / (opp["risk_score"] * 0.5 + 0.5), 1)

        opportunities.sort(key=lambda x: x["score"], reverse=True)
        return opportunities
