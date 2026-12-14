"""SCOPE3 - CVM accounting normalization, period-level quality and TTM.
Internal validation only; no database writes.
"""
import json
import logging
import re
import unicodedata
from collections import defaultdict, Counter
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from .cvm_extractor import open_archive, read_csv_rows, parse_reference_date
from .financial_data_quality import income_diagnostic

logger = logging.getLogger(__name__)
ACCOUNT_CODES = {
    'BPA': {'1': 'total_assets', '1.01': 'current_assets', '1.01.01': 'cash_and_equivalents'},
    'BPP': {'2.01': 'current_liabilities', '2.02': 'noncurrent_liabilities',
            '2.03': 'total_equity', '2.03.01': 'share_capital', '2.03.09': 'noncontrolling_equity'},
    'DRE': {'3.01': 'revenue', '3.03': 'gross_profit', '3.05': 'ebit_reported',
            '3.11': 'consolidated_net_income', '3.11.01': 'parent_net_income',
            '3.11.02': 'noncontrolling_net_income'}
}
BALANCE_FIELDS = ('total_assets', 'current_assets', 'cash_and_equivalents',
                  'current_liabilities', 'noncurrent_liabilities', 'total_equity',
                  'share_capital', 'noncontrolling_equity', 'parent_equity', 'total_liabilities')
INCOME_FIELDS = tuple(ACCOUNT_CODES['DRE'].values())
INCOME_PARTS = ('consolidated_net_income', 'parent_net_income', 'noncontrolling_net_income')


def normalize_text(value):
    text = unicodedata.normalize('NFKD', str(value or '').strip().upper())
    return ' '.join(''.join(c for c in text if not unicodedata.combining(c)).split())


def normalize_cnpj(value):
    digits = re.sub(r'\D', '', str(value or ''))
    return digits if len(digits) == 14 else None


def decimal_value(value):
    if value is None:
        return None
    value = str(value).strip()
    if not value or (',' in value and '.' in value):
        return None
    try:
        number = Decimal(value.replace(',', '.'))
        return number if number.is_finite() else None
    except InvalidOperation:
        return None


def document_version(value):
    try:
        number = int(str(value).strip())
        return number if number >= 1 else None
    except (TypeError, ValueError):
        return None


def monetary_value(row):
    if normalize_text(row.get('MOEDA')) not in ('REAL', 'REAIS', 'BRL', 'R$'):
        return None
    scale = {'UNIDADE': Decimal(1), 'MIL': Decimal(1000), 'MILHAO': Decimal(1000000)}.get(normalize_text(row.get('ESCALA_MOEDA')))
    value = decimal_value(row.get('VL_CONTA'))
    return value * scale if value is not None and scale is not None else None


def _close(a, b, minimum=Decimal(2000)):
    return abs(a - b) <= max(minimum, abs(a) * Decimal('0.00001'))


def _single(values):
    values = list(values)
    return values[0] if len(values) == 1 else None


def _select_file(archive, marker):
    members = [n for n in archive.namelist() if marker in n.lower() and n.lower().endswith('.csv')]
    if len(members) != 1:
        raise RuntimeError(f'Unexpected CVM CSV count: {marker}')
    return members[0]


def load_financial_statements(source, year, *, all_versions=False, supplied_archive=None):
    from contextlib import nullcontext
    documents = {}
    latest = {}
    with (open_archive(source, year) if supplied_archive is None else nullcontext(supplied_archive)) as archive:
        for statement in ('BPA', 'BPP', 'DRE'):
            for row in read_csv_rows(archive, _select_file(archive, f'_{statement.lower()}_con_')):
                cnpj = normalize_cnpj(row.get('CNPJ_CIA'))
                reference = parse_reference_date(row.get('DT_REFER'))
                version = document_version(row.get('VERSAO'))
                if not cnpj or reference is None or version is None:
                    continue
                key = (cnpj, reference)
                latest[key] = max(version, latest.get(key, 0))
                code = str(row.get('CD_CONTA') or '').strip()
                label = normalize_text(row.get('DS_CONTA'))
                # Retain top-level accounts, direct equity children and income attribution.
                if statement == 'BPA':
                    selected = code in ('1', '1.01', '1.01.01')
                elif statement == 'BPP':
                    selected = code.count('.') <= 1 or (code.count('.') == 2 and ('CONTROLADOR' in label or 'CAPITAL SOCIAL' in label))
                else:
                    selected = code.count('.') <= 1 or (code.count('.') == 2 and 'CONTROLADOR' in label)
                if not selected:
                    continue
                end = parse_reference_date(row.get('DT_FIM_EXERC'))
                start = parse_reference_date(row.get('DT_INI_EXERC'))
                order = normalize_text(row.get('ORDEM_EXERC'))
                if end is None or order not in ('ULTIMO', 'PENULTIMO'):
                    continue
                value = monetary_value(row)
                doc = documents.setdefault((cnpj, reference, version), {'name': row.get('DENOM_CIA'), 'rows': {}, 'conflicts': set()})
                # A conflicting duplicate must not be silently selected.
                rk = (statement, code, start, end, order)
                entry = (label, value)
                if rk in doc['rows'] and doc['rows'][rk] != entry:
                    doc['conflicts'].add(rk)
                else:
                    doc['rows'][rk] = entry
    if all_versions:
        for (cnpj, reference), version in latest.items():
            documents.setdefault((cnpj, reference, version), {'name':None,'rows':{},'conflicts':set()})
        for (cnpj, reference, version), doc in documents.items():
            for rk in doc['conflicts']:
                doc['rows'][rk] = (doc['rows'][rk][0], None)
            doc.update(source=source,version=version)
        return documents
    result = {}
    for (cnpj, reference), version in latest.items():
        doc = documents.get((cnpj, reference, version), {'name': None, 'rows': {}, 'conflicts': set()})
        for rk in doc['conflicts']:
            # Preserve account identity, but suppress disputed values.
            doc['rows'][rk] = (doc['rows'][rk][0], None)
        result[(cnpj, reference)] = dict(doc, source=source, version=version)
    logger.info('[CVM FUNDAMENTALS] source=%s year=%s documents=%s', source, year, len(result))
    return result


def _accounts(doc, statement, start, end, order):
    if doc is None:
        return {}
    return {code: entry for (st, code, a, b, o), entry in doc['rows'].items()
            if (st, a, b, o) == (statement, start, end, order)}


def _value(accounts, code, labels):
    label, value = accounts.get(code, ('', None))
    return value if label in labels else None


def _minority_label(label):
    return 'NAO CONTROLADOR' in label


def _parent_label(label):
    return 'CONTROLADOR' in label and not _minority_label(label) and ('ATRIBUID' in label)


def calculate_parent_equity(total_equity, noncontrolling_equity):
    if total_equity is None or noncontrolling_equity is None:
        return None
    return total_equity - noncontrolling_equity


def _balance(doc, reference):
    assets = _accounts(doc, 'BPA', None, reference, 'ULTIMO')
    liabilities = _accounts(doc, 'BPP', None, reference, 'ULTIMO')
    result = dict.fromkeys(BALANCE_FIELDS)
    result['total_assets'] = _value(assets, '1', {'ATIVO TOTAL'})
    equity_code = _single(code for code, (label, _) in liabilities.items()
                          if code.count('.') == 1 and label == 'PATRIMONIO LIQUIDO CONSOLIDADO')
    result['accounting_layout'] = 'UNKNOWN'
    if equity_code is None:
        return result
    result['total_equity'] = liabilities[equity_code][1]
    children = {code: entry for code, entry in liabilities.items()
                if code.startswith(equity_code + '.') and code.count('.') == 2}
    result['noncontrolling_equity'] = _single(v for l, v in children.values() if _minority_label(l))
    direct_parent = _single(v for l, v in children.values() if _parent_label(l))
    derived_parent = calculate_parent_equity(result['total_equity'], result['noncontrolling_equity'])
    if direct_parent is not None and derived_parent is not None and not _close(direct_parent, derived_parent):
        result['parent_equity'] = None
        result['equity_attribution_status'] = 'INCONSISTENT'
    else:
        result['parent_equity'] = derived_parent
        result['equity_attribution_status'] = 'VALID' if derived_parent is not None else 'INCOMPLETE'
    result['share_capital'] = _single(v for l, v in children.values() if l == 'CAPITAL SOCIAL REALIZADO')
    current = _value(liabilities, '2.01', {'PASSIVO CIRCULANTE'})
    noncurrent = _value(liabilities, '2.02', {'PASSIVO NAO CIRCULANTE'})
    if equity_code == '2.03' and liabilities.get('2.01', ('', None))[0] == 'PASSIVO CIRCULANTE' and liabilities.get('2.02', ('', None))[0] == 'PASSIVO NAO CIRCULANTE':
        result['accounting_layout'] = 'CURRENT_NONCURRENT'
        result['current_assets'] = _value(assets, '1.01', {'ATIVO CIRCULANTE'})
        result['cash_and_equivalents'] = _value(assets, '1.01.01', {'CAIXA E EQUIVALENTES DE CAIXA'})
        result['current_liabilities'] = current
        result['noncurrent_liabilities'] = noncurrent
        if current is not None and noncurrent is not None:
            result['total_liabilities'] = current + noncurrent
    elif any('PASSIVOS FINANCEIROS' in l for l, _ in liabilities.values()):
        result['accounting_layout'] = 'FINANCIAL'
        # Independent sum of direct liabilities, not total assets minus equity.
        direct = {code: v for code, (_, v) in liabilities.items() if code.count('.') == 1 and code != equity_code}
        expected = {f'2.{i:02d}' for i in range(1, int(equity_code.split('.')[1]))}
        if direct and set(direct) == expected and all(v is not None for v in direct.values()):
            result['total_liabilities'] = sum(direct.values(), Decimal(0))
    return result


def validate_balance(record):
    assets = record.get('total_assets')
    equity = record.get('total_equity')
    liabilities = record.get('total_liabilities')
    if liabilities is None:
        current, noncurrent = record.get('current_liabilities'), record.get('noncurrent_liabilities')
        if current is not None and noncurrent is not None:
            liabilities = current + noncurrent
    if any(v is None for v in (assets, equity, liabilities)):
        return 'INCOMPLETE'
    return 'VALID' if _close(assets, liabilities + equity) else 'INCONSISTENT'


def _income(doc, start, end, order):
    accounts = _accounts(doc, 'DRE', start, end, order)
    result = dict.fromkeys(INCOME_FIELDS)
    # Only unambiguous consolidated final profit, not intermediate subtotals.
    total_code = _single(code for code, (label, _) in accounts.items()
                         if code.count('.') == 1 and 'CONSOLIDADO DO PERIODO' in label
                         and ('LUCRO' in label or 'PREJUIZO' in label))
    if total_code:
        result['consolidated_net_income'] = accounts[total_code][1]
        children = [entry for code, entry in accounts.items() if code.startswith(total_code + '.') and code.count('.') == 2]
        result['parent_net_income'] = _single(v for l, v in children if _parent_label(l))
        result['noncontrolling_net_income'] = _single(v for l, v in children if _minority_label(l))
    result['revenue'] = _value(accounts, '3.01', {'RECEITA DE VENDA DE BENS E/OU SERVICOS'})
    result['gross_profit'] = _value(accounts, '3.03', {'RESULTADO BRUTO'})
    result['ebit_reported'] = _value(accounts, '3.05', {'RESULTADO ANTES DO RESULTADO FINANCEIRO E DOS TRIBUTOS'})
    return result


def _income_status(record, suffix=''):
    total, parent, minority = (record.get(k + suffix) for k in INCOME_PARTS)
    if any(v is None for v in (total, parent, minority)):
        return 'INCOMPLETE'
    if total != 0 and parent == minority == 0:
        return 'INCONSISTENT'
    return 'VALID' if _close(total, parent + minority) else 'INCONSISTENT'


def _income_residual(period):
    total, parent, minority = (period.get(k) for k in INCOME_PARTS)
    return None if any(v is None for v in (total, parent, minority)) else total - parent - minority


def validate_net_income(record):
    return _income_status(record, '_ttm')


def get_balance_value(document, statement, metric, reference):
    return _balance(document, reference).get(metric)


def get_income_value(document, metric, start, end, order='ULTIMO'):
    return _income(document, start, end, order).get(metric)


def _periods(reference, quarterly, annual):
    if (reference.month, reference.day) not in ((3, 31), (6, 30), (9, 30)):
        return []
    year = reference.year
    return [
        _income(annual, date(year-1, 1, 1), date(year-1, 12, 31), 'ULTIMO'),
        _income(quarterly, date(year, 1, 1), reference, 'ULTIMO'),
        _income(quarterly, date(year-1, 1, 1), reference.replace(year=year-1), 'PENULTIMO')]


def _ttm(metric, periods):
    if len(periods) != 3:
        return None
    values = [p.get(metric) for p in periods]
    if any(v is None for v in values):
        return None
    if metric in INCOME_PARTS[1:] and any(_income_status(p) != 'VALID' for p in periods):
        return None
    return values[0] + values[1] - values[2]


def calculate_ttm(metric, reference, quarterly, annual):
    return _ttm(metric, _periods(reference, quarterly, annual))


def build_company_fundamentals(year):
    annual = load_financial_statements('dfp', year-1)
    quarterly = load_financial_statements('itr', year)
    return build_company_fundamentals_from_documents(annual, quarterly)


def build_company_fundamentals_from_documents(annual, quarterly):
    """Use supplied consolidated documents without downloading them again."""
    documents = dict(quarterly)
    # Annual report is authoritative at the same reference date.
    documents.update(annual)
    latest = {}
    for cnpj, reference in documents:
        latest[cnpj] = max(reference, latest.get(cnpj, reference))
    records = {}
    for cnpj, reference in latest.items():
        doc = documents[(cnpj, reference)]
        record = {'cnpj': cnpj, 'company': doc['name'], 'fundamentals_as_of': reference.isoformat(),
                  'fundamentals_source': 'CVM_' + doc['source'].upper(), 'document_version': doc['version']}
        record.update(_balance(doc, reference))
        if doc['source'] == 'itr':
            periods = _periods(reference, doc, annual.get((cnpj, date(reference.year-1,12,31))))
            statuses = [_income_status(p) for p in periods]
            record['income_period_residuals'] = [_income_residual(p) for p in periods]
            record['income_period_diagnostics'] = [income_diagnostic(*(p.get(k) for k in INCOME_PARTS)) for p in periods]
            for metric in INCOME_FIELDS:
                record[metric+'_ttm'] = _ttm(metric, periods)
        elif (reference.month, reference.day) == (12,31):
            period = _income(doc, date(reference.year,1,1), reference, 'ULTIMO')
            statuses = [_income_status(period)]
            record['income_period_residuals'] = [_income_residual(period)]
            record['income_period_diagnostics'] = [income_diagnostic(*(period.get(k) for k in INCOME_PARTS))]
            for metric in INCOME_FIELDS:
                record[metric+'_ttm'] = period[metric] if metric not in INCOME_PARTS[1:] or statuses[0] == 'VALID' else None
        else:
            statuses = []
            record['income_period_residuals'] = []
            record['income_period_diagnostics'] = []
            record.update({metric+'_ttm': None for metric in INCOME_FIELDS})
        record['income_period_quality'] = statuses
        record['balance_status'] = validate_balance(record)
        final_status = validate_net_income(record)
        record['net_income_status'] = ('INCONSISTENT' if 'INCONSISTENT' in statuses else
                                       'INCOMPLETE' if not statuses or 'INCOMPLETE' in statuses else final_status)
        records[cnpj] = record
    return records


def build_ticker_candidates(year):
    latest = {}
    candidates = defaultdict(set)
    with open_archive('fca', year) as archive:
        member = _select_file(archive, 'valor_mobiliario')
        for row in read_csv_rows(archive, member):
            cnpj = normalize_cnpj(row.get('CNPJ_Companhia'))
            ref = parse_reference_date(row.get('Data_Referencia'))
            ver = document_version(row.get('Versao'))
            if cnpj and ref is not None and ver is not None:
                latest[cnpj] = max((ref, ver), latest.get(cnpj, (ref, ver)))
        for row in read_csv_rows(archive, member):
            cnpj = normalize_cnpj(row.get('CNPJ_Companhia'))
            ref = parse_reference_date(row.get('Data_Referencia'))
            ver = document_version(row.get('Versao'))
            if not cnpj or ref is None or ver is None or latest.get(cnpj) != (ref, ver):
                continue
            ticker = str(row.get('Codigo_Negociacao') or '').strip().upper()
            if re.fullmatch(r'[A-Z0-9]{4,20}', ticker) and any(c.isalpha() for c in ticker):
                candidates[ticker].add(cnpj)
    return candidates


def build_fii_fundamentals(year):
    records, latest, conflicts = {}, {}, set()
    with open_archive('fii', year) as archive:
        member = _select_file(archive, '_complemento_')
        for row in read_csv_rows(archive, member):
            cnpj = normalize_cnpj(row.get('CNPJ_Fundo_Classe'))
            ref = parse_reference_date(row.get('Data_Referencia'))
            ver = document_version(row.get('Versao'))
            if not cnpj or ref is None or ver is None:
                continue
            key = (ref, ver)
            if cnpj in latest and key < latest[cnpj]:
                continue
            record = {'cnpj': cnpj, 'fundamentals_source': 'CVM_FII', 'fundamentals_as_of': ref.isoformat(), 'document_version': ver,
                      'net_equity': decimal_value(row.get('Patrimonio_Liquido')), 'units_issued': decimal_value(row.get('Cotas_Emitidas')),
                      'book_value_per_unit': decimal_value(row.get('Valor_Patrimonial_Cotas')), 'investors': decimal_value(row.get('Total_Numero_Cotistas')),
                      'monthly_dy_raw': decimal_value(row.get('Percentual_Dividend_Yield_Mes'))}
            if latest.get(cnpj) == key:
                if records[cnpj] != record:
                    conflicts.add(cnpj)
            else:
                conflicts.discard(cnpj)
            latest[cnpj], records[cnpj] = key, record
    for cnpj in conflicts:
        records.pop(cnpj, None)
    return records


def test_accounting_rules():
    assert calculate_parent_equity(Decimal(1000), Decimal(100)) == Decimal(900)
    assert calculate_parent_equity(Decimal(1000), None) is None
    assert _income_status(dict(zip(INCOME_PARTS, map(Decimal, [100000, 90000, 10000])))) == 'VALID'
    invalid = dict(zip(INCOME_PARTS, map(Decimal, [100000, 0, 0])))
    assert _income_status(invalid) == 'INCONSISTENT'
    assert _ttm('parent_net_income', [invalid]*3) is None
    assert _ttm('consolidated_net_income', [invalid]*3) == Decimal(100000)
    print('[CVM ACCOUNTING TESTS] SUCCESS')


def test_fundamentals():
    test_accounting_rules()
    year = datetime.now(timezone.utc).year
    companies = build_company_fundamentals(year)
    tickers = build_ticker_candidates(year)
    fiis = build_fii_fundamentals(year)
    if not companies or not tickers or not fiis:
        raise RuntimeError('Empty fundamentals dataset')
    coverage = {k: sum(r.get(k) is not None for r in companies.values()) for k in
                ('total_assets','share_capital','total_equity','noncontrolling_equity','parent_equity','revenue_ttm','ebit_reported_ttm','parent_net_income_ttm')}
    summary = {'companies': len(companies), 'ticker_candidates': len(tickers),
               'ambiguous_tickers': sum(len(v) != 1 for v in tickers.values()), 'company_coverage': coverage,
               'balance_quality': dict(Counter(r['balance_status'] for r in companies.values())),
               'net_income_quality': dict(Counter(r['net_income_status'] for r in companies.values())),
               'accounting_layouts': dict(Counter(r['accounting_layout'] for r in companies.values())),
               'fiis': len(fiis), 'fiis_with_positive_book_value': sum(r['book_value_per_unit'] is not None and r['book_value_per_unit'] > 0 for r in fiis.values()),
               'database_writes': 0}
    print('[CVM FUNDAMENTALS SUMMARY]', json.dumps(summary, indent=2))
    for ticker in ('PETR4','VALE3','WEGE3','ITUB4','BBDC4','BBAS3','SBSP3','TAEE11','NATU3'):
        cnpj = _single(tickers.get(ticker, set()))
        record = companies.get(cnpj)
        print('[CVM SAMPLE]', ticker, json.dumps(record, default=str, ensure_ascii=False))
        if ticker in ('PETR4','VALE3','WEGE3','ITUB4','BBDC4','BBAS3'):
            if record is None or record['balance_status'] != 'VALID' or record['parent_equity'] is None:
                raise RuntimeError(f'Pilot balance validation failed: {ticker}')
            if ticker in ('PETR4','VALE3','WEGE3') and record['net_income_status'] != 'VALID':
                raise RuntimeError(f'Pilot income validation failed: {ticker}')
            if ticker in ('ITUB4','BBDC4','BBAS3') and (record['accounting_layout'] != 'FINANCIAL' or record['ebit_reported_ttm'] is not None):
                raise RuntimeError(f'Financial layout validation failed: {ticker}')
    if not coverage['parent_equity'] or not coverage['parent_net_income_ttm']:
        raise RuntimeError('Required accounting metrics not found')


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO, format='%(levelname)s:%(message)s')
    test_fundamentals()
