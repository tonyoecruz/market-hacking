/**
 * calc_rendafixa.js — Renda Fixa Strategy Definitions
 * =====================================================
 * 4 investment models for Fixed Income.
 * API endpoint: GET /renda-fixa/api/data-estrategia?strategy={id}
 */

const RF_STRATEGIES = [
    {
        id: 'reserva_emergencia',
        name: 'Reserva Emergência',
        icon: '🛡️',
        desc: 'Liquidez diária, emissor seguro (FGC/Tesouro), maior % do CDI',
        columns: ['% CDI', 'Liquidez', 'Aplic. Mín.', 'Garantia'],
        scoreKey: 'rate_val',
        scoreLabel: '% do CDI',
    },
    {
        id: 'ganho_real',
        name: 'Ganho Real (IPCA+)',
        icon: '📈',
        desc: 'Proteção contra inflação longo prazo (> 3 anos) — maior spread acima do IPCA',
        columns: ['Taxa IPCA+', 'Vencimento', 'Alíquota IR', 'Garantia'],
        scoreKey: 'rate_val',
        scoreLabel: 'Spread IPCA+ (%)',
    },
    {
        id: 'trava_preco',
        name: 'Trava de Preço',
        icon: '🔒',
        desc: 'Pré-fixado 1–5 anos — maior taxa nominal anual travada',
        columns: ['Taxa Anual', 'Vencimento', 'Alíquota IR', 'Garantia'],
        scoreKey: 'rate_val',
        scoreLabel: 'Taxa Anual (%)',
    },
    {
        id: 'duelo_tributario',
        name: 'Duelo Tributário',
        icon: '⚖️',
        desc: 'Equivalência Gross-Up — LCI/LCA isentos vs CDB ajustados pelo IR do prazo',
        columns: ['Taxa Equiv.', 'Taxa Nominal', 'Alíquota IR', 'Vencimento'],
        scoreKey: '_taxa_bruta_equiv',
        scoreLabel: 'Taxa Bruta Equiv. (% CDI)',
    },
];

/**
 * Returns display value for Renda Fixa metrics.
 */
function rfMetricValue(item, metricName) {
    const fmtNum = (n, d = 2) => (n == null ? '-' : Number(n).toFixed(d));
    const fmtBRL = (n) => (n == null ? '-' : 'R$ ' + Number(n).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }));

    switch (metricName) {
        case '% CDI':
            return item.rate_val != null ? fmtNum(item.rate_val, 1) + '% CDI' : '-';
        case 'Taxa Nominal':
            return item.rate_val != null ? fmtNum(item.rate_val, 1) + '% CDI' : '-';
        case 'Taxa IPCA+':
        case 'Spread':
            return item.rate_val != null ? 'IPCA + ' + fmtNum(item.rate_val, 1) + '%' : '-';
        case 'Taxa Anual':
            return item.rate_val != null ? fmtNum(item.rate_val, 1) + '% a.a.' : '-';
        case 'Taxa Equiv.':
            return item._taxa_bruta_equiv != null ? fmtNum(item._taxa_bruta_equiv, 1) + '% CDI' : '-';
        case 'Aplic. Mín.':
            return fmtBRL(item.min_investment);
        case 'Garantia':
            return item.safety_rating || '-';
        case 'Tipo':
            return item.type || '-';
        case 'Emissor':
            return item.issuer || '-';
        case 'Liquidez':
            return item.liquidity || '-';
        case 'Vencimento':
            return item.maturity || '-';
        case 'Alíquota IR':
            if (item._is_exempt) {
                return item._aliquota_ir_ref != null
                    ? `Isento (eq. ${fmtNum(item._aliquota_ir_ref, 1)}%)`
                    : 'Isento';
            }
            return item._aliquota_ir != null ? fmtNum(item._aliquota_ir, 1) + '%' : '-';
        default:
            return '-';
    }
}

function rfMetricColor(item, metricName) {
    if (metricName === '% CDI' || metricName === 'Taxa Nominal') {
        return Number(item.rate_val) >= 105 ? 'text-green-400 font-semibold' : 'text-white';
    }
    if (metricName === 'Taxa IPCA+' || metricName === 'Spread') {
        return Number(item.rate_val) >= 7.0 ? 'text-green-400 font-semibold' : 'text-primary font-semibold';
    }
    if (metricName === 'Taxa Anual') {
        return Number(item.rate_val) >= 13.5 ? 'text-green-400 font-semibold' : 'text-primary font-semibold';
    }
    if (metricName === 'Taxa Equiv.') {
        return Number(item._taxa_bruta_equiv) >= 110 ? 'text-green-400 font-semibold' : 'text-white';
    }
    if (metricName === 'Garantia') {
        const g = (item.safety_rating || '').toLowerCase();
        if (g.includes('tesouro')) return 'text-emerald-400 font-medium';
        if (g.includes('fgc')) return 'text-sky-400';
        return 'text-amber-400';
    }
    if (metricName === 'Tipo') {
        const t = (item.type || '').toUpperCase();
        if (t === 'LCI' || t === 'LCA') return 'text-green-400';
        if (t === 'CRI' || t === 'CRA') return 'text-yellow-400';
        return '';
    }
    if (metricName === 'Alíquota IR') {
        return item._is_exempt ? 'text-green-400 font-medium' : 'text-gray-300';
    }
    return 'text-gray-300';
}
