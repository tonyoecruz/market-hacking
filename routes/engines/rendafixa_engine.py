"""
RENDA FIXA ENGINE — Strategy-based Screener
=============================================
Implements 4 investment models for Fixed Income:

  1. reserva_emergencia — Daily liquidity, safe issuers, sort by % CDI
  2. ganho_real         — IPCA+ with > 3yr maturity, sort by spread
  3. trava_preco        — Pre-fixed, 1–5yr, sort by highest rate
  4. duelo_tributario   — Gross-up equivalence, sort by equivalent gross rate
"""

import logging
from datetime import date, datetime
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

_EXEMPT_TYPES = (
    'LCI',
    'LCA',
    'CRI',
    'CRA',
    'DEB. INCENTIVADA',
    'DEBÊNTURE INCENTIVADA',
    'DEBENTURE INCENTIVADA',
    'LCD',
)


def _parse_date(d: str) -> Optional[datetime]:
    """Try parsing date string in common formats."""
    for fmt in ('%Y-%m-%d', '%d/%m/%Y', '%Y/%m/%d'):
        try:
            return datetime.strptime(str(d), fmt)
        except (ValueError, TypeError):
            continue
    return None


def _days_to_maturity(maturity_str: str, reference_date: Optional[date] = None) -> int:
    """Calculate calendar days until maturity using pure date diff (no time-of-day off-by-one)."""
    d = _parse_date(maturity_str)
    if d is None:
        return 0
    ref = reference_date or datetime.now().date()
    delta = d.date() - ref
    return max(delta.days, 0)


def _ir_aliquota(days: int) -> float:
    """Brazilian regressive Income Tax table for fixed income."""
    if days <= 180:
        return 0.225
    elif days <= 360:
        return 0.20
    elif days <= 720:
        return 0.175
    else:
        return 0.15


def _is_exempt(product_type: str, rate_type: str = '') -> bool:
    """Check if product is income tax exempt for PF."""
    if str(product_type or '').strip().upper() in _EXEMPT_TYPES:
        return True
    return 'isento' in str(rate_type or '').lower()


def _enrich_tax_fields(item: Dict, days: int) -> Dict:
    """Attach consistent maturity, tax bracket, exemption flag, and gross-up equivalent rate."""
    entry = dict(item)
    product_type = entry.get('type', 'CDB')
    rate_type = entry.get('rate_type', '')
    rate_val = float(entry.get('rate_val', 0) or 0)
    bracket = _ir_aliquota(days)
    exempt = _is_exempt(product_type, rate_type)

    entry['_days_to_maturity'] = days
    entry['_is_exempt'] = exempt
    entry['_aliquota_ir_ref'] = round(bracket * 100, 1)
    if exempt:
        entry['_aliquota_ir'] = 0.0
        entry['_taxa_bruta_equiv'] = round(rate_val / (1 - bracket), 2) if bracket < 1 else round(rate_val, 2)
    else:
        entry['_aliquota_ir'] = round(bracket * 100, 1)
        entry['_taxa_bruta_equiv'] = round(rate_val, 2)
    return entry


def _is_ipca_rate(rate_type_lower: str) -> bool:
    return any(k in rate_type_lower for k in ('ipca', 'inflação', 'inflacao'))


def _is_prefixed_rate(rate_type_lower: str) -> bool:
    return not _is_ipca_rate(rate_type_lower) and any(
        k in rate_type_lower for k in ('pré', 'pre', 'prefixado')
    )


def _is_cdi_or_selic_rate(rate_type_lower: str) -> bool:
    if _is_ipca_rate(rate_type_lower) or _is_prefixed_rate(rate_type_lower):
        return False
    if not rate_type_lower:
        return True
    return any(k in rate_type_lower for k in ('pos', 'pós', 'isento', 'cdi', 'selic'))


# ══════════════════════════════════════════════════════════════════════════════
# MODEL IMPLEMENTATIONS
# ══════════════════════════════════════════════════════════════════════════════

def _model_reserva_emergencia(data: List[Dict]) -> tuple:
    """
    Reserva de Emergência (Liquidez e Segurança)
    Filters: Pós-fixado CDI/Selic (sem marcação a mercado), Liquidez Diária,
             Emissor seguro (FGC ou Tesouro), >= 6 meses vencimento
    Sort:    Descending % CDI
    """
    caveats = []
    filtered = []

    for item in data:
        rate_type = str(item.get('rate_type', '')).lower()
        if not _is_cdi_or_selic_rate(rate_type):
            continue

        # Must have daily liquidity without mark-to-market volatility
        liq = str(item.get('liquidity', '')).lower()
        if 'marcação' in liq or 'marcacao' in liq:
            continue
        if not any(k in liq for k in ('diária', 'diaria', 'd+0', 'd+1')):
            continue

        # Must be safe issuer (FGC or Tesouro)
        safety = str(item.get('safety_rating', '')).lower()
        if 'fgc' not in safety and 'tesouro' not in safety:
            continue

        # Maturity >= 6 months
        days = _days_to_maturity(item.get('maturity', ''))
        if days < 180:
            continue

        filtered.append(_enrich_tax_fields(item, days))

    # Sort by rate_val (% CDI) descending, then lowest min_investment and risk_score
    filtered.sort(
        key=lambda x: (
            float(x.get('rate_val', 0) or 0),
            -float(x.get('min_investment', 0) or 0),
            -int(x.get('risk_score', 3) or 3),
        ),
        reverse=True,
    )

    if not filtered:
        caveats.append("Nenhum título pós-fixado de liquidez diária elegível para Reserva de Emergência.")
    else:
        caveats.append(
            "Filtrado para títulos pós-fixados (CDI/Selic) com liquidez diária sem marcação a mercado e garantia FGC ou Tesouro."
        )

    score_col = {'key': 'rate_val', 'label': '% do CDI', 'pct': False}
    return filtered, score_col, caveats


def _model_ganho_real(data: List[Dict]) -> tuple:
    """
    Ganho Real Longo Prazo (IPCA+)
    Filters: Indexador = IPCA+, Vencimento >= 3 anos (1095 dias)
    Sort:    Descending spread real acima do IPCA
    """
    caveats = []
    filtered = []

    for item in data:
        rate_type = str(item.get('rate_type', '')).lower()
        if not _is_ipca_rate(rate_type):
            continue

        # Maturity >= 3 years (1095 days)
        days = _days_to_maturity(item.get('maturity', ''))
        if days < 1095:
            continue

        filtered.append(_enrich_tax_fields(item, days))

    # Sort by spread above IPCA descending, tie-break exempt first and lower risk
    filtered.sort(
        key=lambda x: (
            float(x.get('rate_val', 0) or 0),
            1 if x.get('_is_exempt') else 0,
            -int(x.get('risk_score', 3) or 3),
        ),
        reverse=True,
    )

    if not filtered:
        caveats.append("Nenhum título IPCA+ com vencimento >= 3 anos encontrado nos dados atuais.")
    else:
        caveats.append(
            "Títulos IPCA+ sofrem marcação a mercado antes do vencimento; o ganho real contratado é garantido se levado até a data final."
        )

    score_col = {'key': 'rate_val', 'label': 'Spread IPCA+ (%)', 'pct': False}
    return filtered, score_col, caveats


def _model_trava_preco(data: List[Dict]) -> tuple:
    """
    Trava de Preço (Pré-Fixado)
    Filters: Indexador = Pré-fixado, Vencimento 1–5 anos (365–1825 dias)
    Sort:    Descending taxa anual nominal
    """
    caveats = []
    filtered = []

    for item in data:
        rate_type = str(item.get('rate_type', '')).lower()
        if not _is_prefixed_rate(rate_type):
            continue

        days = _days_to_maturity(item.get('maturity', ''))
        # 1–5 years = 365–1825 days
        if days < 365 or days > 1825:
            continue

        filtered.append(_enrich_tax_fields(item, days))

    # Sort by annual nominal % descending, tie-break exempt first and lower risk
    filtered.sort(
        key=lambda x: (
            float(x.get('rate_val', 0) or 0),
            1 if x.get('_is_exempt') else 0,
            -int(x.get('risk_score', 3) or 3),
        ),
        reverse=True,
    )

    if not filtered:
        caveats.append("Nenhum título Pré-fixado com vencimento entre 1 e 5 anos encontrado.")
    else:
        caveats.append(
            "Indicada para ciclos de queda de juros (travando taxa nominal entre 1 e 5 anos). Resgates antecipados sofrem marcação a mercado."
        )

    score_col = {'key': 'rate_val', 'label': 'Taxa Anual (%)', 'pct': False}
    return filtered, score_col, caveats


def _model_duelo_tributario(data: List[Dict]) -> tuple:
    """
    Duelo Tributário (Equivalência Gross-Up % do CDI)
    Compara títulos indexados ao CDI tributados (CDB/Tesouro) vs isentos (LCI/LCA/CRI/CRA).
    Formula: Taxa Bruta Equiv (% CDI) = Taxa Isenta / (1 - Alíquota IR regressiva do prazo)
    Sort:    Descending Taxa Bruta Equivalente
    """
    caveats = []
    processed = []

    for item in data:
        rate_type = str(item.get('rate_type', '')).lower()
        if not _is_cdi_or_selic_rate(rate_type):
            continue

        days = _days_to_maturity(item.get('maturity', ''))
        processed.append(_enrich_tax_fields(item, days))

    # Sort by gross equivalent (% CDI) descending, tie-break exempt first and lower risk
    processed.sort(
        key=lambda x: (
            float(x.get('_taxa_bruta_equiv', 0) or 0),
            1 if x.get('_is_exempt') else 0,
            -int(x.get('risk_score', 3) or 3),
        ),
        reverse=True,
    )

    if not processed:
        caveats.append("Nenhum título indexado ao CDI encontrado para o comparativo Gross-Up.")
    else:
        caveats.append(
            "Gross-Up CDI: converte taxas isentas (LCI/LCA) em % do CDI bruto equivalente pela alíquota regressiva de IR (22,5% a 15%) do prazo de cada título."
        )

    score_col = {'key': '_taxa_bruta_equiv', 'label': 'Taxa Bruta Equiv. (% CDI)', 'pct': False}
    return processed, score_col, caveats


# ══════════════════════════════════════════════════════════════════════════════
# DISPATCHER
# ══════════════════════════════════════════════════════════════════════════════
_MODELS = {
    'reserva_emergencia': _model_reserva_emergencia,
    'ganho_real':         _model_ganho_real,
    'trava_preco':        _model_trava_preco,
    'duelo_tributario':   _model_duelo_tributario,
}


# ══════════════════════════════════════════════════════════════════════════════
# PUBLIC API
# ══════════════════════════════════════════════════════════════════════════════
def apply_rendafixa_strategy(
    data: List[Dict],
    strategy: str,
) -> tuple:
    """
    Apply a Renda Fixa strategy engine.

    Args:
        data: list of dicts from FixedIncomeManager.get_top_opportunities()
        strategy: strategy identifier

    Returns:
        (filtered_data, score_col, caveats)
    """
    model_fn = _MODELS.get(strategy)
    if not model_fn:
        logger.warning(f"[rendafixa_engine] unknown strategy '{strategy}'")
        return data, {}, [f"Modelo '{strategy}' não encontrado."]

    try:
        result, score_col, caveats = model_fn(data)
    except Exception as e:
        logger.error(f"[rendafixa_engine] error in model '{strategy}': {e}", exc_info=True)
        return [], {}, [f"Erro ao executar modelo: {str(e)}"]

    return result, score_col, caveats
