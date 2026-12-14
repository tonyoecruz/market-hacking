"""SCOPE3 market scheduler: validated updates and private BRAPI persistence pilot."""
import logging
import os
import sys
import threading
from datetime import datetime, timezone
from contextlib import contextmanager
import pandas as pd
import numpy as np
from sqlalchemy import text
from modules.production_controls import collectors_enabled, legacy_allowed, flag

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import data_utils
from database.db_manager import DatabaseManager
from modules.statusinvest_extractor import enrich_queda_maximo

logger = logging.getLogger(__name__)
db = DatabaseManager()
_local_lock = threading.Lock()
_LOCK_ID = 731029451

class DataUpdateError(RuntimeError):
    pass

@contextmanager
def _cycle_lock():
    """Transaction advisory lock also works with PostgreSQL transaction poolers."""
    if not _local_lock.acquire(blocking=False):
        yield False
        return
    try:
        if db.engine.dialect.name == 'postgresql':
            with db.engine.begin() as conn:
                acquired = conn.execute(text('SELECT pg_try_advisory_xact_lock(:key)'),
                                        {'key': _LOCK_ID}).scalar()
                yield bool(acquired)
        else:
            yield True
    finally:
        _local_lock.release()


def _validate_dataframe(df, source, required_columns=None):
    required = required_columns or ['ticker', 'price']
    if not isinstance(df, pd.DataFrame) or df.empty:
        raise DataUpdateError(f'{source}: nenhum registro recebido')
    if not set(required).issubset(df.columns):
        raise DataUpdateError(f'{source}: colunas obrigatorias ausentes')
    df = df.dropna(subset=['ticker']).copy()
    df['ticker'] = df['ticker'].astype(str).str.strip().str.upper()
    df['price'] = pd.to_numeric(df['price'], errors='coerce')
    df = df[(df['ticker'] != '') & ~df['ticker'].isin(['NONE','NAN','NULL']) &
            np.isfinite(df['price']) & (df['price'] > 0)].drop_duplicates('ticker')
    if df.empty:
        raise DataUpdateError(f'{source}: nenhum registro valido')
    logger.info('%s: %s registros validos', source, len(df))
    return df


def _validate_saved_count(count, source):
    if count is None or count <= 0:
        raise DataUpdateError(f'{source}: nenhum registro salvo')
    return int(count)


def _calculate_graham_magic(df):
    df = df.copy()
    for c in ('lpa','vpa','price','ev_ebit','roic','liquidezmediadiaria'):
        if c not in df:
            df[c] = np.nan
        df[c] = pd.to_numeric(df[c], errors='coerce').replace([np.inf,-np.inf], np.nan)
    valid = (df.lpa > 0) & (df.vpa > 0) & (df.price > 0)
    df['ValorJusto'] = np.nan
    df['Margem'] = np.nan
    df.loc[valid,'ValorJusto'] = np.sqrt(22.5 * df.loc[valid,'lpa'] * df.loc[valid,'vpa'])
    df.loc[valid,'Margem'] = df.loc[valid,'ValorJusto'] / df.loc[valid,'price'] - 1
    cols = ['Score','MagicRank','R_EV','R_ROIC']
    df = df.drop(columns=cols, errors='ignore')
    magic = df[(df.ev_ebit > 0) & (df.roic > 0)].copy()
    magic['R_EV'] = magic.ev_ebit.rank(ascending=True)
    magic['R_ROIC'] = magic.roic.rank(ascending=False)
    magic['Score'] = magic.R_EV + magic.R_ROIC
    magic['MagicRank'] = magic.Score.rank(ascending=True)
    return df.merge(magic[['ticker']+cols], on='ticker', how='left')


def update_stocks_br():
    if not legacy_allowed("stocks_br"): raise DataUpdateError("Legacy collector disabled")
    df = _validate_dataframe(data_utils.get_data_acoes(), 'StatusInvest BR Stocks')
    df['IsETF'] = df.ticker.apply(data_utils.is_likely_etf)
    df = _validate_dataframe(df[~df.IsETF], 'BR Stocks')
    df = _calculate_graham_magic(df)
    try:
        df = _validate_dataframe(enrich_queda_maximo(df.copy()), 'BR enrichment')
    except Exception:
        logger.warning('BR enrichment unavailable')
    return _validate_saved_count(db.save_stocks(df, market='BR'), 'BR Stocks')


def update_stocks_us():
    # Legacy database saver skips NULL updates and could preserve mislabeled values.
    # Fail closed until authorized replacement data and migration are verified.
    raise DataUpdateError("US legacy refresh withheld: verified market feed and migration required")


def update_fiis():
    if not legacy_allowed("fiis"): raise DataUpdateError("Legacy collector disabled")
    df = _validate_dataframe(data_utils.get_data_fiis(), 'StatusInvest FIIs')
    return _validate_saved_count(db.save_fiis(df, market='BR'), 'FIIs')


def update_etfs_br():
    if not legacy_allowed("etfs_br"): raise DataUpdateError("Legacy collector disabled")
    import yfinance as yf
    symbols = list(dict.fromkeys(data_utils.KNOWN_ETFS))
    batch = yf.download([f'{t}.SA' for t in symbols], period='5d', interval='1d',
                        group_by='ticker', auto_adjust=False, progress=False,
                        threads=False, timeout=20)
    rows = []
    for ticker in symbols:
        try:
            frame = batch[f'{ticker}.SA'] if isinstance(batch.columns,pd.MultiIndex) else batch
            row = frame.dropna(subset=['Close']).iloc[-1]
            price, volume = float(row['Close']), float(row['Volume'])
            if np.isfinite(price) and price > 0 and np.isfinite(volume) and volume >= 0:
                rows.append({'ticker':ticker,'price':price,'liquidezmediadiaria':price*volume})
        except (KeyError, IndexError, TypeError, ValueError):
            continue
    df = _validate_dataframe(pd.DataFrame(rows), 'Yahoo BR ETFs')
    count = _validate_saved_count(db.save_etfs(df, market='BR'), 'BR ETFs')
    logger.info('BR ETFs saved %s/%s requested', count, len(symbols))
    return count


def update_etfs_us():
    # Legacy database saver skips NULL updates and could preserve mislabeled values.
    # Fail closed until authorized replacement data and migration are verified.
    raise DataUpdateError("US legacy refresh withheld: verified market feed and migration required")


def update_etfs():
    total = 0
    for updater in (update_etfs_br, update_etfs_us):
        try:
            total += updater()
        except Exception:
            logger.exception('ETF market update failed')
    return _validate_saved_count(total, 'ETFs')


def _log_update_safely(asset_type, market, status, count, error_message, started_at):
    try:
        db.log_update(asset_type=asset_type, market=market, status=status,
                      records_updated=count, error_message=error_message,
                      started_at=started_at, completed_at=datetime.now())
    except Exception:
        logger.exception('Failed to persist update log')


def _run_update(name, asset_type, market, updater):
    start = datetime.now()
    try:
        count = _validate_saved_count(updater(), name)
        _log_update_safely(asset_type, market, 'success', count, None, start)
        return {'success':True,'count':count,'message':f'SUCCESS ({count})'}
    except Exception as exc:
        msg = str(exc)[:1000]
        logger.error('%s: ERROR - %s', name, msg)
        _log_update_safely(asset_type, market, 'error', 0, msg, start)
        return {'success':False,'count':0,'message':f'ERROR: {msg}'}


def _save_brapi_internal_quotes(quotes):
    """Store the latest validated pilot quotes in an internal schema only."""
    types = {'PETR4': 'stocks', 'MXRF11': 'fiis', 'BOVA11': 'etfs'}
    if quotes.empty:
        return 0
    statement = text("""
        INSERT INTO scope3_market_internal.brapi_quotes
            (asset_type, market, ticker, currency, price, price_as_of,
             price_fetched_at, price_source)
        VALUES
            (:asset_type, :market, :ticker, :currency, :price, :price_as_of,
             :price_fetched_at, :price_source)
        ON CONFLICT (asset_type, market, ticker) DO UPDATE SET
            currency = EXCLUDED.currency,
            price = EXCLUDED.price,
            price_as_of = EXCLUDED.price_as_of,
            price_fetched_at = EXCLUDED.price_fetched_at,
            price_source = EXCLUDED.price_source
        WHERE scope3_market_internal.brapi_quotes.price_as_of < EXCLUDED.price_as_of
    """)
    count = 0
    with db.engine.begin() as conn:
        for row in quotes.to_dict('records'):
            kind = types.get(row['ticker'])
            if not kind or row['market'] != 'BR' or row['currency'] != 'BRL' or row['price_source'] != 'BRAPI_QUOTE':
                raise DataUpdateError('Unexpected internal quote identity')
            payload = {k: row[k] for k in ('ticker','market','currency','price','price_source')}
            payload['asset_type'] = kind
            payload['price_as_of'] = pd.Timestamp(row['price_as_of']).to_pydatetime()
            payload['price_fetched_at'] = pd.Timestamp(row['price_fetched_at']).to_pydatetime()
            count += conn.execute(statement, payload).rowcount
    return count


def _brapi_pilot():
    """Internal persistence pilot, max three requests per UTC day.

    A separate reservation permits one additional batch on the transition day.
    No writes to public stocks, fiis or etfs; no public redistribution.
    Called under the distributed market cycle lock.
    """
    if not os.getenv('BRAPI_TOKEN','').strip():
        return 'SKIPPED: token not configured'
    if db.engine.dialect.name != 'postgresql':
        return 'SKIPPED: internal quote storage requires PostgreSQL'
    day = datetime.now(timezone.utc).date().isoformat()
    key = 'brapi_internal_last_reserved_utc'
    if db.get_setting(key) == day:
        return 'SKIPPED: daily internal pilot already reserved'
    # Check storage before reserving or consuming any API calls.
    with db.engine.connect() as conn:
        conn.execute(text('SELECT ticker FROM scope3_market_internal.brapi_quotes LIMIT 0'))
    db.set_setting(key, day, 'BRAPI internal pilot daily reservation (UTC)')
    quotes = data_utils.get_verified_br_quotes(['PETR4','MXRF11','BOVA11'], max_requests=3)
    saved = _save_brapi_internal_quotes(quotes)
    logger.info('[BRAPI INTERNAL] attempted=%s valid=%s saved=%s collection=%s; public writes=0',
                quotes.attrs.get('attempted'), len(quotes), saved, quotes.attrs.get('status'))
    return f"{quotes.attrs.get('status','ERROR')} ({len(quotes)} verified; {saved} internal writes)"


def _cvm_fii_internal_refresh():
    from modules.cvm_checkpoints import run_isolated
    return run_isolated(flag("CVM_FII_INTERNAL_ENABLED"), _cvm_fii_with_private_db)


def _cvm_fii_with_private_db(db):
    """Opt-in daily private refresh; legacy public jobs are unchanged."""
    if db.engine.dialect.name != "postgresql":
        raise DataUpdateError("CVM internal refresh requires PostgreSQL")
    from modules.cvm_fii_refresh import collect, persist_snapshots
    now = datetime.now(timezone.utc)
    day = now.date().isoformat()
    key = "cvm_fii_internal_last_reserved_utc"
    if db.get_setting(key) == day:
        return "SKIPPED: CVM FII daily collection already reserved"
    with db.engine.connect() as conn:
        conn.execute(text("SELECT cnpj FROM scope3_market_internal.cvm_fii_latest LIMIT 0"))
    db.set_setting(key, day, "CVM internal FII daily reservation (UTC)")
    rows, summary = collect(now.year, now.date())
    saved = persist_snapshots(db.engine, rows, summary)
    logger.info("[CVM FII INTERNAL] collected=%s writes=%s valid=%s review=%s; public writes=0",
                len(rows), saved, summary["valid_book_value"], summary["book_value_review"])
    return f"SUCCESS ({len(rows)} collected; {saved} private writes)"

def update_all_data():
    if not collectors_enabled(): return {'status':'SKIPPED: master collector switch disabled'}
    with _cycle_lock() as acquired:
        if not acquired:
            logger.warning('Market update skipped: another cycle is running')
            return {'status':'SKIPPED: concurrent update'}
        cycle_id = None
        if os.getenv("DATA_HEALTH_HISTORY_ENABLED","false").strip().lower()=="true":
            try:
                from modules.data_health_center import start_cycle
                cycle_id = start_cycle(db.engine)
            except Exception:
                logger.warning("Data Health cycle start unavailable")
        results = None
        try:
            results = _update_all_data_locked()
            return results
        finally:
            if cycle_id:
                try:
                    from modules.data_health_center import finish_cycle
                    finish_cycle(db.engine,cycle_id,results)
                except Exception:
                    logger.warning("Data Health cycle completion unavailable")


def _update_all_data_locked():
    results = {}
    try:
        if os.getenv("BRAPI_MARKET_ENGINE_ENABLED","false").strip().lower()=="true" and os.getenv("BRAPI_ON_DEMAND_ONLY","true").strip().lower()=="true":
            results["brapi_market_internal"] = "SKIPPED: on-demand mode"
            results["brapi_pilot"] = "SKIPPED: on-demand mode"
        elif os.getenv("BRAPI_MARKET_ENGINE_ENABLED","false").strip().lower()=="true":
            from modules.brapi_market_data import refresh
            results['brapi_market_internal'] = refresh(
                db.engine,enabled=True,token=os.getenv("BRAPI_TOKEN","").strip())
            results['brapi_pilot'] = "SKIPPED: consolidated budget engine enabled"
        elif flag('SCOPE3_BRAPI_PILOT_ENABLED'):
            results['brapi_pilot'] = _brapi_pilot()
        else:
            results['brapi_pilot'] = 'SKIPPED: pilot disabled'
    except Exception as exc:
        logger.error('[BRAPI INTERNAL] failed: %s', type(exc).__name__)
        key = 'brapi_market_internal' if os.getenv("BRAPI_MARKET_ENGINE_ENABLED","false").strip().lower()=="true" else 'brapi_pilot'
        results[key] = 'ERROR: BRAPI refresh failed'
    try:
        results['cvm_fii_internal'] = _cvm_fii_internal_refresh()
    except Exception as exc:
        logger.error("[CVM FII INTERNAL] failed: %s", type(exc).__name__)
        results['cvm_fii_internal'] = "ERROR: internal refresh failed"
    try:
        from modules.cvm_stock_refresh import refresh_if_due
        from modules.cvm_checkpoints import run_isolated
        results['cvm_stock_internal'] = run_isolated(flag("CVM_STOCK_INTERNAL_ENABLED"), lambda private_db: refresh_if_due(private_db, enabled=True))
    except Exception as exc:
        logger.error("[CVM STOCK INTERNAL] failed: %s", type(exc).__name__)
        results['cvm_stock_internal'] = "ERROR: internal refresh failed"
    try:
        from modules.b3_market_data import refresh_if_configured
        results['b3_internal'] = refresh_if_configured(
            db, enabled=os.getenv("B3_FILE_INTAKE_ENABLED","false").strip().lower()=="true",
            manifest_path=os.getenv("B3_AUTHORIZED_MANIFEST_PATH"))
    except Exception as exc:
        logger.error("[B3 INTERNAL] failed: %s",type(exc).__name__)
        results['b3_internal'] = "ERROR: authorized file intake failed"
    try:
        from modules.dividend_yield_engine import refresh_if_configured
        results['dividend_internal'] = refresh_if_configured(
            db, enabled=os.getenv("DIVIDEND_FILE_INTAKE_ENABLED","false").strip().lower()=="true",
            manifest_path=os.getenv("DIVIDEND_AUTHORIZED_MANIFEST_PATH"))
    except Exception as exc:
        logger.error("[DIVIDEND INTERNAL] failed: %s",type(exc).__name__)
        results['dividend_internal'] = "ERROR: authorized dividend intake failed"
    try:
        from modules.cvm_fii_yield_history import refresh_if_due
        from modules.cvm_checkpoints import run_isolated
        results['cvm_fii_yield_history'] = run_isolated(flag("CVM_FII_YIELD_HISTORY_ENABLED"), lambda private_db: refresh_if_due(private_db, enabled=True))
    except Exception as exc:
        logger.error("[CVM FII YIELD HISTORY] failed: %s",type(exc).__name__)
        results['cvm_fii_yield_history'] = "ERROR: monthly yield history failed"
    try:
        from modules.us_market_data import refresh_if_due
        results['us_sec_internal'] = refresh_if_due(
            db,enabled=os.getenv("US_SEC_ENABLED","false").strip().lower()=="true",
            contact=os.getenv("SEC_CONTACT_EMAIL"))
    except Exception as exc:
        logger.error("[US SEC INTERNAL] failed: %s",type(exc).__name__)
        results['us_sec_internal'] = "ERROR: SEC refresh failed"
    try:
        from modules.us_market_data import market_refresh
        results['us_market_internal'] = market_refresh(
            db,enabled=os.getenv("US_MARKET_INTAKE_ENABLED","false").strip().lower()=="true",
            manifest=os.getenv("US_AUTHORIZED_MANIFEST_PATH"))
    except Exception as exc:
        logger.error("[US MARKET INTERNAL] failed: %s",type(exc).__name__)
        results['us_market_internal'] = "ERROR: authorized market intake failed"
    jobs = [('stocks_br','stocks','BR',update_stocks_br),
            ('stocks_us','stocks','US',update_stocks_us),
            ('fiis','fiis','BR',update_fiis),
            ('etfs_br','etfs','BR',update_etfs_br),
            ('etfs_us','etfs','US',update_etfs_us)]
    details = {name:(_run_update(name, kind, market, fn) if legacy_allowed(name) and market!='US' else {'success':False,'count':0,'message':'SKIPPED: legacy collector withheld'}) for name,kind,market,fn in jobs}
    results.update({name:result['message'] for name,result in details.items()})
    a,b = details['etfs_br'],details['etfs_us']
    total = a['count']+b['count']
    results['etfs'] = f'SUCCESS ({total})' if a['success'] and b['success'] else (f'PARTIAL ({total})' if total else 'SKIPPED: ETF collectors withheld' if all(x['message'].startswith('SKIPPED') for x in (a,b)) else 'ERROR: No ETFs updated')
    from modules.data_health_center import outcome
    statuses = {name:outcome(value) for name,value in results.items()}
    failed = sorted(name for name,value in statuses.items() if name!='etfs' and value not in ('SUCCESS','SKIPPED','SKIPPED_BUDGET_OR_CACHE','DISABLED'))
    if failed:
        logger.warning("SCOPE3_COLLECTOR_ALERT failed_jobs=%s",','.join(failed))
    logger.info("Market cycle outcomes: %s",statuses)
    return results


async def update_flipping():
    """Update House Flipping data for all monitored cities"""
    from modules.house_flipping import SerperAgencyDiscovery, AgencyCrawler, calculate_flipping_opportunity

    cities = db.get_flipping_cities()
    if not cities:
        logger.info("[FLIPPING] No monitored cities to update")
        return 0

    logger.info(f"[FLIPPING] Updating {len(cities)} monitored cities...")
    total = 0

    for city_record in cities:
        city = city_record["city"]
        try:
            logger.info(f"[FLIPPING] Scanning '{city}'...")

            # Discover agencies
            discovery = SerperAgencyDiscovery()
            agencies = await discovery.discover(city)
            if not agencies:
                logger.warning(f"[FLIPPING] No agencies found for '{city}'")
                continue

            # Crawl
            crawler = AgencyCrawler()
            listings = await crawler.crawl_all_agencies(agencies, city)
            if not listings:
                logger.warning(f"[FLIPPING] No listings extracted for '{city}'")
                continue

            # Analyze
            df = pd.DataFrame(listings)
            df['Valor Total'] = pd.to_numeric(df['Valor Total'], errors='coerce')
            df['Area (m2)'] = pd.to_numeric(df['Area (m2)'], errors='coerce')
            df = df.dropna(subset=['Valor Total', 'Area (m2)'])

            if df.empty:
                continue

            df_analyzed = calculate_flipping_opportunity(df)
            results = df_analyzed.to_dict('records')

            # Save to cache
            count = db.save_flipping_listings(city, results)
            total += count
            logger.info(f"[FLIPPING] Saved {count} listings for '{city}'")

        except Exception as e:
            logger.error(f"[FLIPPING] Error updating '{city}': {e}", exc_info=True)

    logger.info(f"[FLIPPING] Update complete: {total} total listings across {len(cities)} cities")
    return total


def cleanup_old_logs():
    """Remove old update logs"""
    db.cleanup_logs(days=7)


def cleanup_inactive_flipping_cities():
    """Remove flipping cities not accessed in 30 days"""
    removed = db.cleanup_inactive_flipping_cities(days=30)
    if removed:
        logger.info(f"[FLIPPING] Cleaned up {removed} inactive cities (30+ days)")
    return removed
