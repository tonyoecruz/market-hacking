
"""
SCOPE3 - Market Data Updater
Market data collection, validation, ranking and monitoring.
"""

import logging
import os
import sys

from datetime import datetime

import pandas as pd
import numpy as np

sys.path.insert(
    0,
    os.path.dirname(
        os.path.dirname(os.path.abspath(__file__))
    )
)

import data_utils

from database.db_manager import DatabaseManager
from modules.statusinvest_extractor import enrich_queda_maximo


logger = logging.getLogger(__name__)
db = DatabaseManager()


# ============================================
# DATA VALIDATION
# ============================================

class DataUpdateError(RuntimeError):
    """Market data collection or storage failure."""
    pass


def _validate_dataframe(df, source, required_columns=None):

    if df is None or not isinstance(df, pd.DataFrame):
        raise DataUpdateError(
            f"{source}: resposta inválida"
        )

    if df.empty:
        raise DataUpdateError(
            f"{source}: nenhum registro recebido"
        )

    df = df.copy()

    required_columns = required_columns or [
        'ticker',
        'price'
    ]

    missing = [
        column for column in required_columns
        if column not in df.columns
    ]

    if missing:
        raise DataUpdateError(
            f"{source}: colunas ausentes: {missing}"
        )

    initial_count = len(df)

    df = df.dropna(subset=['ticker'])

    df['ticker'] = (
        df['ticker']
        .astype(str)
        .str.strip()
        .str.upper()
    )

    df = df[
        (df['ticker'] != '') &
        (~df['ticker'].isin(['NAN', 'NONE', 'NULL']))
    ].copy()

    if 'price' in df.columns:

        df['price'] = pd.to_numeric(
            df['price'],
            errors='coerce'
        )

        df = df[
            np.isfinite(df['price']) &
            (df['price'] > 0)
        ].copy()

    df = df.drop_duplicates(
        subset=['ticker'],
        keep='last'
    )

    rejected = initial_count - len(df)

    if rejected:

        logger.warning(
            "%s: %s registros inválidos ou duplicados",
            source,
            rejected
        )

    if df.empty:

        raise DataUpdateError(
            f"{source}: nenhum registro válido"
        )

    logger.info(
        "%s: %s registros válidos de %s recebidos",
        source,
        len(df),
        initial_count
    )

    return df


def _validate_saved_count(count, source):

    if count is None or count <= 0:

        raise DataUpdateError(
            f"{source}: nenhum registro salvo no banco"
        )

    return int(count)


# ============================================
# GRAHAM AND MAGIC FORMULA
# ============================================

def _calculate_graham_magic(df):

    df = df.copy()

    numeric_columns = [
        'lpa',
        'vpa',
        'price',
        'ev_ebit',
        'roic',
        'liquidezmediadiaria'
    ]

    for column in numeric_columns:

        if column not in df.columns:

            df[column] = np.nan

        df[column] = pd.to_numeric(
            df[column],
            errors='coerce'
        )

        df[column] = df[column].replace(
            [np.inf, -np.inf],
            np.nan
        )

    # Graham Formula
    df['ValorJusto'] = np.nan
    df['Margem'] = np.nan

    valid_graham = (
        (df['lpa'] > 0) &
        (df['vpa'] > 0) &
        (df['price'] > 0)
    )

    df.loc[valid_graham, 'ValorJusto'] = np.sqrt(
        22.5
        * df.loc[valid_graham, 'lpa']
        * df.loc[valid_graham, 'vpa']
    )

    df.loc[valid_graham, 'Margem'] = (
        df.loc[valid_graham, 'ValorJusto']
        / df.loc[valid_graham, 'price']
    ) - 1

    # Magic Formula
    ranking_columns = [
        'Score',
        'MagicRank',
        'R_EV',
        'R_ROIC'
    ]

    df = df.drop(
        columns=ranking_columns,
        errors='ignore'
    )

    df_magic = df[
        (df['ev_ebit'] > 0) &
        (df['roic'] > 0)
    ].copy()

    if not df_magic.empty:

        df_magic['R_EV'] = (
            df_magic['ev_ebit']
            .rank(ascending=True)
        )

        df_magic['R_ROIC'] = (
            df_magic['roic']
            .rank(ascending=False)
        )

        df_magic['Score'] = (
            df_magic['R_EV']
            + df_magic['R_ROIC']
        )

        df_magic['MagicRank'] = (
            df_magic['Score']
            .rank(ascending=True)
        )

        df = df.merge(

            df_magic[
                [
                    'ticker',
                    'Score',
                    'MagicRank',
                    'R_EV',
                    'R_ROIC'
                ]
            ],

            on='ticker',
            how='left'

        )

    else:

        for column in ranking_columns:
            df[column] = np.nan

    logger.info(
        "Graham: %s registros elegíveis",
        int(valid_graham.sum())
    )

    logger.info(
        "Magic Formula: %s registros elegíveis",
        len(df_magic)
    )

    return df


# ============================================
# BRAZILIAN STOCKS
# ============================================

def update_stocks_br():

    logger.info(
        "Fetching BR stocks from StatusInvest..."
    )

    df = data_utils.get_data_acoes()

    df = _validate_dataframe(
        df,
        "StatusInvest BR Stocks"
    )

    # Filter out ETFs
    df['IsETF'] = df['ticker'].apply(
        data_utils.is_likely_etf
    )

    df = df[~df['IsETF']].copy()

    if df.empty:

        raise DataUpdateError(
            "BR Stocks: nenhum ativo após filtragem"
        )

    # Calculate investment rankings
    df = _calculate_graham_magic(df)

    # Enrich with 52-week high data
    try:

        logger.info(
            "Fetching 52-week high data..."
        )

        enriched = enrich_queda_maximo(
            df.copy()
        )

        if (
            isinstance(enriched, pd.DataFrame)
            and not enriched.empty
        ):

            df = _validate_dataframe(
                enriched,
                "BR Stocks enriched"
            )

        else:

            logger.warning(
                "52-week high: no enrichment returned"
            )

    except Exception as exc:

        logger.warning(
            "52-week high enrichment failed: %s",
            type(exc).__name__
        )

    count = db.save_stocks(
        df,
        market='BR'
    )

    count = _validate_saved_count(
        count,
        "BR Stocks"
    )

    logger.info(
        "Saved %s BR stocks",
        count
    )

    return count


# ============================================
# US STOCKS
# ============================================

def update_stocks_us():

    logger.info(
        "Fetching US stocks from TradingView..."
    )

    df = data_utils.get_data_usa()

    df = _validate_dataframe(
        df,
        "TradingView US Stocks"
    )

    df = _calculate_graham_magic(df)

    count = db.save_stocks(
        df,
        market='US'
    )

    count = _validate_saved_count(
        count,
        "US Stocks"
    )

    logger.info(
        "Saved %s US stocks",
        count
    )

    return count


# ============================================
# REAL ESTATE FUNDS - FIIs
# ============================================

def update_fiis():

    logger.info(
        "Fetching FIIs from StatusInvest..."
    )

    df = data_utils.get_data_fiis()

    df = _validate_dataframe(
        df,
        "StatusInvest FIIs"
    )

    count = db.save_fiis(
        df,
        market='BR'
    )

    count = _validate_saved_count(
        count,
        "FIIs"
    )

    logger.info(
        "Saved %s FIIs",
        count
    )

    return count


# ============================================
# BRAZILIAN ETFs
# ============================================

def update_etfs_br():

    import yfinance as yf

    logger.info(
        "Fetching BR ETFs via yfinance..."
    )

    tickers = list(
        data_utils.KNOWN_ETFS
    )

    if not tickers:

        raise DataUpdateError(
            "BR ETFs: nenhuma lista de ativos"
        )

    tickers_sa = [
        f"{ticker}.SA"
        for ticker in tickers
    ]

    batch = yf.download(

        tickers_sa,

        period="5d",

        interval="1d",

        group_by='ticker',

        auto_adjust=False,

        progress=False,

        threads=False,

        timeout=20

    )

    if batch is None or batch.empty:

        raise DataUpdateError(
            "Yahoo Finance: nenhum ETF retornado"
        )

    etf_data = []

    for ticker in tickers:

        ticker_sa = f"{ticker}.SA"

        try:

            if isinstance(
                batch.columns,
                pd.MultiIndex
            ):

                df_ticker = batch[ticker_sa]

            else:

                if len(tickers_sa) != 1:
                    continue

                df_ticker = batch

            if df_ticker.empty:
                continue

            df_ticker = df_ticker.dropna(
                subset=['Close']
            )

            if df_ticker.empty:
                continue

            last_row = df_ticker.iloc[-1]

            price = float(
                last_row['Close']
            )

            volume = float(
                last_row['Volume']
            )

            if (
                not np.isfinite(price)
                or price <= 0
            ):
                continue

            if (
                not np.isfinite(volume)
                or volume < 0
            ):
                continue

            # Daily traded value proxy
            traded_value = volume * price

            etf_data.append({

                'ticker': ticker,

                'price': price,

                'liquidezmediadiaria': traded_value

            })

        except Exception as exc:

            logger.warning(
                "BR ETF %s unavailable: %s",
                ticker,
                type(exc).__name__
            )

    if not etf_data:

        raise DataUpdateError(
            "BR ETFs: nenhum registro válido"
        )

    df_br = pd.DataFrame(
        etf_data
    )

    df_br = _validate_dataframe(
        df_br,
        "Yahoo Finance BR ETFs"
    )

    count = db.save_etfs(
        df_br,
        market='BR'
    )

    count = _validate_saved_count(
        count,
        "BR ETFs"
    )

    logger.info(
        "BR ETFs: saved %s of %s requested",
        count,
        len(tickers)
    )

    if count < len(tickers):

        logger.warning(
            "BR ETFs: partial coverage, %s missing",
            len(tickers) - count
        )

    return count


# ============================================
# US ETFs
# ============================================

def update_etfs_us():

    logger.info(
        "Fetching US ETFs from TradingView..."
    )

    df = data_utils.get_data_usa_etfs()

    df = _validate_dataframe(

        df,

        "TradingView US ETFs",

        required_columns=[
            'ticker',
            'price',
            'liquidezmediadiaria'
        ]

    )

    df = df[
        [
            'ticker',
            'price',
            'liquidezmediadiaria'
        ]
    ].copy()

    count = db.save_etfs(
        df,
        market='US'
    )

    count = _validate_saved_count(
        count,
        "US ETFs"
    )

    logger.info(
        "Saved %s US ETFs",
        count
    )

    return count


# ============================================
# ETF AGGREGATE - BACKWARD COMPATIBILITY
# ============================================

def update_etfs():

    total_count = 0
    failures = []

    for market, updater in [

        ('BR', update_etfs_br),

        ('US', update_etfs_us)

    ]:

        try:

            total_count += updater()

        except Exception as exc:

            failures.append(
                market
            )

            logger.error(
                "ETF %s update failed: %s",
                market,
                str(exc)
            )

    if total_count == 0:

        raise DataUpdateError(
            "ETF update failed for all markets"
        )

    if failures:

        logger.warning(
            "ETF update partially successful. "
            "Failed markets: %s",
            failures
        )

    return total_count


# ============================================
# UPDATE MONITORING
# ============================================

def _log_update_safely(

    asset_type,

    market,

    status,

    count,

    error_message,

    started_at

):

    try:

        db.log_update(

            asset_type=asset_type,

            market=market,

            status=status,

            records_updated=count,

            error_message=error_message,

            started_at=started_at,

            completed_at=datetime.now()

        )

    except Exception as exc:

        logger.error(
            "Failed to persist update log: %s",
            type(exc).__name__
        )


def _run_update(

    name,

    asset_type,

    market,

    updater

):

    started_at = datetime.now()

    logger.info(
        "Starting update: %s",
        name
    )

    try:

        count = updater()

        count = _validate_saved_count(
            count,
            name
        )

        _log_update_safely(

            asset_type,

            market,

            'success',

            count,

            None,

            started_at

        )

        logger.info(
            "%s: SUCCESS (%s)",
            name,
            count
        )

        return {
            'success': True,
            'count': count,
            'message': f"SUCCESS ({count})"
        }

    except Exception as exc:

        error_message = str(exc)[:1000]

        logger.error(
            "%s: ERROR - %s",
            name,
            error_message
        )

        _log_update_safely(

            asset_type,

            market,

            'error',

            0,

            error_message,

            started_at

        )

        return {

            'success': False,

            'count': 0,

            'message': f"ERROR: {error_message}"

        }


# ============================================
# COMPLETE MARKET UPDATE
# ============================================

def update_all_data():

    logger.info("=" * 80)

    logger.info(
        "Starting complete market update at %s",
        datetime.now()
    )

    logger.info("=" * 80)

    jobs = [

        (
            'stocks_br',
            'stocks',
            'BR',
            update_stocks_br
        ),

        (
            'stocks_us',
            'stocks',
            'US',
            update_stocks_us
        ),

        (
            'fiis',
            'fiis',
            'BR',
            update_fiis
        ),

        (
            'etfs_br',
            'etfs',
            'BR',
            update_etfs_br
        ),

        (
            'etfs_us',
            'etfs',
            'US',
            update_etfs_us
        )

    ]

    details = {}

    for index, job in enumerate(
        jobs,
        start=1
    ):

        name, asset_type, market, updater = job

        logger.info(
            "[%s/%s] %s",
            index,
            len(jobs),
            name
        )

        details[name] = _run_update(

            name,

            asset_type,

            market,

            updater

        )

    results = {

        name: result['message']

        for name, result in details.items()

    }

    # Preserve legacy aggregated ETFs result
    etfs_br = details['etfs_br']
    etfs_us = details['etfs_us']

    etf_count = (
        etfs_br['count']
        + etfs_us['count']
    )

    if (
        etfs_br['success']
        and etfs_us['success']
    ):

        results['etfs'] = (
            f"SUCCESS ({etf_count})"
        )

    elif etf_count > 0:

        results['etfs'] = (
            f"PARTIAL ({etf_count})"
        )

    else:

        results['etfs'] = (
            "ERROR: No ETFs updated"
        )

    successful_jobs = sum(

        result['success']

        for result in details.values()

    )

    total_updated = sum(

        result['count']

        for result in details.values()

    )

    if successful_jobs == len(jobs):

        cycle_status = "SUCCESS"

    elif successful_jobs > 0:

        cycle_status = "PARTIAL"

    else:

        cycle_status = "ERROR"

    logger.info("=" * 80)

    logger.info(
        "Market update status: %s",
        cycle_status
    )

    logger.info(
        "Successful collectors: %s/%s",
        successful_jobs,
        len(jobs)
    )

    logger.info(
        "Total records updated: %s",
        total_updated
    )

    logger.info(
        "Update results: %s",
        results
    )

    logger.info("=" * 80)

    return results


# ============================================
# HOUSE FLIPPING - PRESERVED
# ============================================

async def update_flipping():

    from modules.house_flipping import (

        SerperAgencyDiscovery,

        AgencyCrawler,

        calculate_flipping_opportunity

    )

    cities = db.get_flipping_cities()

    if not cities:

        logger.info(
            "[FLIPPING] No monitored cities to update"
        )

        return 0

    logger.info(
        "[FLIPPING] Updating %s monitored cities...",
        len(cities)
    )

    total = 0

    for city_record in cities:

        city = city_record["city"]

        try:

            logger.info(
                "[FLIPPING] Scanning '%s'...",
                city
            )

            discovery = SerperAgencyDiscovery()

            agencies = await discovery.discover(
                city
            )

            if not agencies:

                logger.warning(
                    "[FLIPPING] No agencies found for '%s'",
                    city
                )

                continue

            crawler = AgencyCrawler()

            listings = await crawler.crawl_all_agencies(
                agencies,
                city
            )

            if not listings:

                logger.warning(
                    "[FLIPPING] No listings extracted for '%s'",
                    city
                )

                continue

            df = pd.DataFrame(listings)

            df['Valor Total'] = pd.to_numeric(

                df['Valor Total'],

                errors='coerce'

            )

            df['Area (m2)'] = pd.to_numeric(

                df['Area (m2)'],

                errors='coerce'

            )

            df = df.dropna(

                subset=[
                    'Valor Total',
                    'Area (m2)'
                ]

            )

            if df.empty:

                continue

            df_analyzed = (
                calculate_flipping_opportunity(df)
            )

            results = df_analyzed.to_dict(
                'records'
            )

            count = db.save_flipping_listings(

                city,

                results

            )

            total += count

            logger.info(

                "[FLIPPING] Saved %s listings for '%s'",

                count,

                city

            )

        except Exception as exc:

            logger.error(

                "[FLIPPING] Error updating '%s': %s",

                city,

                str(exc),

                exc_info=True

            )

    logger.info(

        "[FLIPPING] Update complete: "
        "%s listings across %s cities",

        total,

        len(cities)

    )

    return total


# ============================================
# MAINTENANCE
# ============================================

def cleanup_old_logs():

    db.cleanup_logs(days=7)


def cleanup_inactive_flipping_cities():

    removed = db.cleanup_inactive_flipping_cities(
        days=30
    )

    if removed:

        logger.info(

            "[FLIPPING] Cleaned up %s inactive cities",

            removed

        )

    return removed
