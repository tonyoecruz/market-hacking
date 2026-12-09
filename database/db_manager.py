"""
Database Manager for Market Data
Handles all database operations for stocks, ETFs, FIIs
"""
import os
import logging
from sqlalchemy import create_engine, and_, text
from sqlalchemy.orm import sessionmaker, Session
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timedelta, timezone
import math
from typing import List, Optional, Dict
import pandas as pd
import numpy as np

from database.orm_models import Base, StockDB, ETFDB, FIIDB, UpdateLogDB, SystemSettingsDB, FlippingCityDB, FlippingListingDB, InvestorPersonaDB, SubscriptionPlanDB, PromoCodeDB

logger = logging.getLogger(__name__)


# Database URL - SQLite for local, PostgreSQL for production
DATABASE_URL = os.getenv('DATABASE_URL', 'sqlite:///./market_data.db')

# CORREÇÃO: Forçar driver postgresql para compatibilidade com SQLAlchemy
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg2://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg2://", 1)

# Logging database connection
if 'sqlite' in DATABASE_URL:
    logger.warning("⚠️  USING LOCAL SQLITE DATABASE - Data will not persist on Render!")
    logger.info(f"📂 Database file: {DATABASE_URL}")
    
    # Warn if running in likely cloud environment
    if os.getenv('RENDER') or os.getenv('PORT'):
        logger.error("❌ CLOUD ENVIRONMENT DETECTED WITHOUT 'DATABASE_URL'!")
        logger.error("👉 Please set DATABASE_URL (PostgreSQL) in Render Environment Variables.")
else:
    logger.info("🔌 Connecting to PostgreSQL database...")
    # Mask password for security
    safe_url = DATABASE_URL.split('@')[-1] if '@' in DATABASE_URL else '***'
    logger.info(f"🔗 Host: {safe_url}")

# Database Connection Configuration
connect_args = {}
engine_args = {
    "echo": False,
    "pool_pre_ping": True
}

# Check if using Supavisor (Transaction Mode) - Port 6543
if ':6543' in DATABASE_URL:
    logger.info("⚡ Using Supabase Connection Pooler (Transaction Mode)")
    from sqlalchemy.pool import NullPool
    engine_args["poolclass"] = NullPool
    # Reduce overhead for pooler connection
    engine_args["pool_pre_ping"] = False

# Create engine
engine = create_engine(
    DATABASE_URL,
    **engine_args
)

# Create session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def init_database():
    """Initialize database tables and run migrations for new columns"""
    Base.metadata.create_all(bind=engine)

    # Migrate existing tables: add columns that may not exist yet
    _migrate_columns = [
        ("stocks", "dy", "FLOAT"),
        ("stocks", "div_pat", "FLOAT"),
        ("stocks", "cagr_lucros", "FLOAT"),     # CAGR Lucros 5 anos
        ("stocks", "liq_corrente", "FLOAT"),    # Liquidez Corrente
        # ── NEW: Hybrid Screener V2.0 ──────────────────────────────────────
        ("stocks", "margem_liquida", "FLOAT"),  # Margem Líquida %
        ("stocks", "ev_ebitda", "FLOAT"),       # EV/EBITDA
        ("stocks", "payout", "FLOAT"),          # Payout %
        ("stocks", "valor_mercado", "FLOAT"),   # Valor de Mercado
        ("stocks", "div_liq_ebitda", "FLOAT"),  # Dívida Líq/EBIT
        ("stocks", "roe", "FLOAT"),             # ROE %
        ("stocks", "roa", "FLOAT"),             # ROA %
        # V3.0: Full StatusInvest API columns
        ("stocks", "p_ebit", "FLOAT"),
        ("stocks", "p_sr", "FLOAT"),
        ("stocks", "peg_ratio", "FLOAT"),
        ("stocks", "p_ativo", "FLOAT"),
        ("stocks", "p_capital_giro", "FLOAT"),
        ("stocks", "p_ativo_circulante", "FLOAT"),
        ("stocks", "giro_ativos", "FLOAT"),
        ("stocks", "margem_bruta", "FLOAT"),
        ("stocks", "margem_ebit", "FLOAT"),
        ("stocks", "pl_ativo", "FLOAT"),
        ("stocks", "passivo_ativo", "FLOAT"),
        ("stocks", "cagr_receitas", "FLOAT"),
        ("stocks", "queda_maximo", "FLOAT"),
        ("investor_personas", "voice_id", "VARCHAR(100) DEFAULT 'pt-BR-AntonioNeural'"),
        ("investor_personas", "sources", "TEXT"),
        ("flipping_cities", "last_accessed_at", "TIMESTAMP"),
        ("flipping_listings", "regiao", "VARCHAR(50)"),
        ("fiis", "empresa", "VARCHAR"),
        ("fiis", "segmento", "VARCHAR"),
    ]
    with engine.connect() as conn:
        for table, column, col_type in _migrate_columns:
            try:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {col_type}"))
                conn.commit()
                print(f"  + Added column {table}.{column}")
            except Exception:
                conn.rollback()  # CRITICAL: reset connection after failed ALTER TABLE

    print("Database initialized successfully")


def get_db() -> Session:
    """Get database session"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class DatabaseManager:
    """Manager class for all database operations"""
    
    def __init__(self):
        self.engine = engine
        self.SessionLocal = SessionLocal
    
    # ==================== VERIFIED QUOTES ====================

    def save_verified_quotes(self, df: pd.DataFrame, asset_type: str, market: str) -> int:
        """Update only existing assets, using verified provider quote timestamps.

        No network calls, no inserts, no replacement of fundamental inputs.
        Quotes without timestamps, out-of-order quotes and invalid prices are skipped.
        Activate only after ranking consumers enforce data freshness.
        """
        models = {'stocks': StockDB, 'etfs': ETFDB, 'fiis': FIIDB}
        if asset_type not in models or market not in ('BR', 'US'):
            raise ValueError('Invalid asset type or market')
        if not isinstance(df, pd.DataFrame):
            raise TypeError('Expected a DataFrame')
        model = models[asset_type]
        now = datetime.now(timezone.utc)
        db = self.SessionLocal()
        count = 0
        try:
            for row in df.to_dict('records'):
                ticker = row.get('ticker')
                source = row.get('price_source')
                if not isinstance(ticker, str) or not ticker.strip() or len(ticker.strip()) > 20:
                    continue
                if row.get('market') != market or source != 'BRAPI_QUOTE' or market != 'BR':
                    continue
                if row.get('currency') != 'BRL':
                    continue
                if not isinstance(row.get('price_timestamp_verified'), (bool, np.bool_)) or not row['price_timestamp_verified']:
                    continue
                try:
                    price = float(row['price'])
                    as_of = pd.Timestamp(row['price_as_of'])
                    fetched = pd.Timestamp(row['price_fetched_at'])
                    if pd.isna(as_of) or pd.isna(fetched) or as_of.tzinfo is None or fetched.tzinfo is None:
                        continue
                    as_of = as_of.tz_convert('UTC').to_pydatetime()
                    fetched = fetched.tz_convert('UTC').to_pydatetime()
                except (TypeError, ValueError, KeyError, OverflowError):
                    continue
                if not math.isfinite(price) or price <= 0 or not as_of <= fetched <= now:
                    continue
                values = {
                    'price': price,
                    'price_as_of': as_of,
                    'price_fetched_at': fetched,
                    'price_source': source,
                    'updated_at': datetime.now(),
                }
                # Price-dependent derived metrics must not be presented as recalculated.
                # Preserve raw fundamentals (EPS, book value, ROIC, etc.).
                if asset_type == 'stocks':
                    values.update(ranking_calculated_at=None, valor_justo=None,
                                  margem=None, magic_rank=None, pl=None, pvp=None,
                                  dy=None, ev_ebit=None, ev_ebitda=None, p_ebit=None,
                                  p_sr=None, peg_ratio=None, p_ativo=None,
                                  p_capital_giro=None, p_ativo_circulante=None,
                                  valor_mercado=None, queda_maximo=None)
                elif asset_type == 'fiis':
                    values.update(ranking_calculated_at=None, dy=None, pvp=None)
                # No intraday volume is written into an average daily liquidity field.
                affected = db.query(model).filter(
                    model.ticker == ticker.strip().upper(), model.market == market,
                    (model.price_as_of.is_(None) | (model.price_as_of < as_of))
                ).update(values, synchronize_session=False)
                count += affected
            db.commit()
            return count
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    # ==================== STOCKS ====================
    
    def save_stocks(self, df: pd.DataFrame, market: str) -> int:
        """
        Save or update stocks from DataFrame using optimized batch processing
        Returns: number of records saved
        """
        db = self.SessionLocal()
        try:
            # 1. Sanitize Data (CRITICAL: Replace NaN with None)
            df = df.replace({pd.NA: None, float('nan'): None, np.nan: None})
            
            # Remove duplicate tickers
            df = df.drop_duplicates(subset=['ticker'], keep='first')
            
            # Valid columns — ALL StatusInvest API fields + calculated fields
            valid_columns = [
                'ticker', 'market', 'empresa', 'setor', 'price', 'lpa', 'vpa',
                'pl', 'pvp', 'roic', 'ev_ebit', 'dy', 'liquidezmediadiaria', 'div_pat',
                'valor_justo', 'margem', 'magic_rank',
                'cagr_lucros', 'liq_corrente',
                'roe', 'roa',
                'margem_liquida', 'ev_ebitda', 'payout', 'valor_mercado', 'div_liq_ebitda',
                # V3.0: Full StatusInvest API columns
                'p_ebit', 'p_sr', 'peg_ratio', 'p_ativo', 'p_capital_giro',
                'p_ativo_circulante', 'giro_ativos', 'margem_bruta', 'margem_ebit',
                'pl_ativo', 'passivo_ativo', 'cagr_receitas', 'queda_maximo',
                # Legacy calculated field names
                'ValorJusto', 'Margem', 'MagicRank'
            ]
            
            # 2. Get existing tickers for this market (Bulk Query)
            existing_tickers = set(
                x[0] for x in db.query(StockDB.ticker).filter(StockDB.market == market).all()
            )
            
            new_objects = []
            count = 0
            
            for _, row in df.iterrows():
                ticker = str(row['ticker']).strip().upper()
                
                # Filter valid columns
                stock_data = {k: v for k, v in row.to_dict().items() if k in valid_columns}
                
                # Remap columns
                if 'MagicRank' in stock_data: stock_data['magic_rank'] = stock_data.pop('MagicRank')
                if 'ValorJusto' in stock_data: stock_data['valor_justo'] = stock_data.pop('ValorJusto')
                if 'Margem' in stock_data: stock_data['margem'] = stock_data.pop('Margem')
                
                stock_data['ticker'] = ticker
                stock_data = {k: v for k, v in stock_data.items() if v is not None or k in ('valor_justo', 'margem', 'magic_rank')}
                stock_data['market'] = market
                stock_data['updated_at'] = datetime.now()
                # Legacy collectors do not provide verified reference times.
                if 'price' in stock_data:
                    stock_data.update(price_as_of=None, price_source=None, price_fetched_at=None)
                stock_data.update(fundamentals_as_of=None, fundamentals_source=None,
                                  fundamentals_fetched_at=None, ranking_calculated_at=None)
                
                if ticker in existing_tickers:
                    # UPDATE (Use update statement if possible, but ORM update is fine for now)
                    # For massive updates, bulk_update_mappings is better, but this loop is safer for now
                    affected = db.query(StockDB).filter(
                        StockDB.ticker == ticker, StockDB.market == market,
                        StockDB.price_as_of.is_(None)
                    ).update(stock_data)
                    if not affected:
                        continue
                else:
                    # INSERT (Collect for bulk insert)
                    new_objects.append(StockDB(**stock_data))
                
                count += 1
                
                # Commit updates in chunks to avoid timeout
                if count % 200 == 0:
                    db.commit()
            
            # Bulk Insert New Records
            if new_objects:
                db.bulk_save_objects(new_objects)
            
            db.commit()
            logger.info(f"Successfully saved {count} {market} stocks ({len(new_objects)} new)")
            return count
            
        except Exception as e:
            db.rollback()
            logger.error(f"Error in save_stocks ({market}): {str(e)}", exc_info=True)
            raise e
        finally:
            db.close()
    
    def get_stocks(self, market: Optional[str] = None, min_liq: Optional[float] = None) -> List[Dict]:
        """Get stocks from database"""
        db = self.SessionLocal()
        try:
            query = db.query(StockDB)
            
            if market:
                query = query.filter(StockDB.market == market)
            
            if min_liq:
                query = query.filter(StockDB.liquidezmediadiaria >= min_liq)
            
            stocks = query.all()
            return [stock.to_dict() for stock in stocks]
        finally:
            db.close()
    
    def get_stock_by_ticker(self, ticker: str, market: str) -> Optional[Dict]:
        """Get single stock by ticker"""
        db = self.SessionLocal()
        try:
            stock = db.query(StockDB).filter(
                and_(StockDB.ticker == ticker, StockDB.market == market)
            ).first()
            return stock.to_dict() if stock else None
        finally:
            db.close()
    
    def search_assets(self, query: str, limit: int = 20, market: str = '', asset_type: str = '') -> List[Dict]:
        """Search stocks, ETFs, and FIIs by ticker across all markets.
        Optional filters: market (BR/US), asset_type (stock/etf/fii)"""
        db = self.SessionLocal()
        try:
            pattern = f"%{query.upper()}%"
            results = []
            
            # Search stocks (if no asset_type filter or asset_type == 'stock')
            if not asset_type or asset_type == 'stock':
                q = db.query(StockDB).filter(StockDB.ticker.ilike(pattern))
                if market:
                    q = q.filter(StockDB.market == market.upper())
                stocks = q.limit(limit).all()
                for s in stocks:
                    d = s.to_dict()
                    d['asset_type'] = 'stock'
                    results.append(d)
            
            # Search ETFs (if no asset_type filter or asset_type == 'etf')
            if not asset_type or asset_type == 'etf':
                q = db.query(ETFDB).filter(ETFDB.ticker.ilike(pattern))
                if market:
                    if hasattr(ETFDB, 'market'):
                        q = q.filter(ETFDB.market == market.upper())
                etfs = q.limit(limit).all()
                for e in etfs:
                    d = e.to_dict()
                    d['asset_type'] = 'etf'
                    results.append(d)
            
            # Search FIIs (if no asset_type filter or asset_type == 'fii')
            if not asset_type or asset_type == 'fii':
                q = db.query(FIIDB).filter(FIIDB.ticker.ilike(pattern))
                if market:
                    if hasattr(FIIDB, 'market'):
                        q = q.filter(FIIDB.market == market.upper())
                fiis = q.limit(limit).all()
                for f in fiis:
                    d = f.to_dict()
                    d['asset_type'] = 'fii'
                    results.append(d)
            
            return results[:limit]
        finally:
            db.close()
    
    # ==================== ETFs ====================
    
    def save_etfs(self, df: pd.DataFrame, market: str) -> int:
        """Save or update ETFs using optimized batch processing"""
        db = self.SessionLocal()
        try:
            # Sanitize Data
            df = df.replace({pd.NA: None, float('nan'): None, np.nan: None})
            
            valid_columns = ['ticker', 'market', 'empresa', 'price', 'liquidezmediadiaria']
            
            # Bulk Query Existing
            existing_tickers = set(
                x[0] for x in db.query(ETFDB.ticker).filter(ETFDB.market == market).all()
            )
            
            new_objects = []
            count = 0
            
            for _, row in df.iterrows():
                ticker = row['ticker']
                etf_data = {k: v for k, v in row.to_dict().items() if k in valid_columns}
                etf_data = {k: v for k, v in etf_data.items() if v is not None or k in ('valor_justo', 'margem', 'magic_rank')}
                etf_data['market'] = market
                ticker = str(ticker).strip().upper()
                etf_data['ticker'] = ticker
                if 'price' in etf_data:
                    etf_data.update(price_as_of=None, price_source=None, price_fetched_at=None)
                
                if ticker in existing_tickers:
                    # Update
                    etf_data['updated_at'] = datetime.now()
                    affected = db.query(ETFDB).filter(
                        ETFDB.ticker == ticker, ETFDB.market == market,
                        ETFDB.price_as_of.is_(None)
                    ).update(etf_data)
                    if not affected:
                        continue
                else:
                    # Insert
                    new_objects.append(ETFDB(**etf_data))
                count += 1
            
            if new_objects:
                db.bulk_save_objects(new_objects)
            
            db.commit()
            return count
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()
    
    def get_etfs(self, market: Optional[str] = None) -> List[Dict]:
        """Get ETFs from database"""
        db = self.SessionLocal()
        try:
            query = db.query(ETFDB)
            
            if market:
                query = query.filter(ETFDB.market == market)
            
            etfs = query.all()
            return [etf.to_dict() for etf in etfs]
        finally:
            db.close()
    
    # ==================== FIIs ====================
    
    def save_fiis(self, df: pd.DataFrame, market: str) -> int:
        """Save or update FIIs using optimized batch processing"""
        db = self.SessionLocal()
        try:
            # Sanitize Data
            df = df.replace({pd.NA: None, float('nan'): None, np.nan: None})

            # Remove duplicate tickers (StatusInvest may return duplicates)
            df = df.drop_duplicates(subset=['ticker'], keep='first')

            valid_columns = ['ticker', 'market', 'empresa', 'segmento', 'price', 'dy', 'pvp', 'liquidezmediadiaria']

            # Query ALL existing tickers (unique constraint is on ticker alone, not ticker+market)
            existing_tickers = set(
                x[0] for x in db.query(FIIDB.ticker).filter(FIIDB.market == market).all()
            )

            new_objects = []
            count = 0
            seen_tickers = set()

            for _, row in df.iterrows():
                ticker = str(row['ticker']).strip().upper()
                if ticker in seen_tickers:
                    continue
                seen_tickers.add(ticker)

                fii_data = {k: v for k, v in row.to_dict().items() if k in valid_columns}
                fii_data['ticker'] = ticker
                fii_data = {k: v for k, v in fii_data.items() if v is not None or k in ('valor_justo', 'margem', 'magic_rank')}
                fii_data['market'] = market
                if 'price' in fii_data:
                    fii_data.update(price_as_of=None, price_source=None, price_fetched_at=None)
                fii_data.update(fundamentals_as_of=None, fundamentals_source=None,
                                fundamentals_fetched_at=None, ranking_calculated_at=None)

                if ticker in existing_tickers:
                    # Update
                    fii_data['updated_at'] = datetime.now()
                    affected = db.query(FIIDB).filter(
                        FIIDB.ticker == ticker, FIIDB.market == market,
                        FIIDB.price_as_of.is_(None)
                    ).update(fii_data)
                    if not affected:
                        continue
                else:
                    # Insert
                    new_objects.append(FIIDB(**fii_data))
                    existing_tickers.add(ticker)  # Prevent duplicate inserts
                count += 1

                # Commit in chunks
                if count % 200 == 0:
                    db.commit()

            if new_objects:
                db.bulk_save_objects(new_objects)

            db.commit()
            logger.info(f"Successfully saved {count} FIIs ({len(new_objects)} new)")
            return count
        except Exception as e:
            db.rollback()
            logger.error(f"Error in save_fiis: {str(e)}", exc_info=True)
            raise e
        finally:
            db.close()
    
    def get_fiis(self, market: Optional[str] = None, min_dy: Optional[float] = None) -> List[Dict]:
        """Get FIIs from database"""
        db = self.SessionLocal()
        try:
            query = db.query(FIIDB)
            
            if market:
                query = query.filter(FIIDB.market == market)
            
            if min_dy:
                query = query.filter(FIIDB.dy >= min_dy)
            
            fiis = query.all()
            return [fii.to_dict() for fii in fiis]
        finally:
            db.close()
    
    # ==================== UPDATE LOGS ====================
    
    def log_update(
        self,
        asset_type: str,
        market: str,
        status: str,
        records_updated: int = 0,
        error_message: str = None,
        started_at: datetime = None,
        completed_at: datetime = None
    ) -> int:
        """Log an update operation"""
        db = self.SessionLocal()
        try:
            duration = None
            if started_at and completed_at:
                duration = int((completed_at - started_at).total_seconds())
            
            log = UpdateLogDB(
                asset_type=asset_type,
                market=market,
                status=status,
                records_updated=records_updated,
                error_message=error_message,
                started_at=started_at or datetime.now(),
                completed_at=completed_at or datetime.now(),
                duration_seconds=duration
            )
            
            db.add(log)
            db.commit()
            return log.id
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()
    
    def get_last_update(self, asset_type: str, market: Optional[str] = None) -> Optional[Dict]:
        """Get last successful update for asset type"""
        db = self.SessionLocal()
        try:
            query = db.query(UpdateLogDB).filter(
                and_(
                    UpdateLogDB.asset_type == asset_type,
                    UpdateLogDB.status == 'success',
                    UpdateLogDB.records_updated > 0
                )
            )
            
            if market:
                query = query.filter(UpdateLogDB.market == market)
            
            log = query.order_by(UpdateLogDB.completed_at.desc()).first()
            return log.to_dict() if log else None
        finally:
            db.close()
    
    def get_update_logs(self, limit: int = 50) -> List[Dict]:
        """Get recent update logs"""
        db = self.SessionLocal()
        try:
            logs = db.query(UpdateLogDB).order_by(
                UpdateLogDB.completed_at.desc()
            ).limit(limit).all()
            return [log.to_dict() for log in logs]
        finally:
            db.close()
    
    # ==================== UTILITY ====================
    
    def cleanup_old_data(self, days: int = 7):
        """Remove data older than specified days"""
        db = self.SessionLocal()
        try:
            cutoff_date = datetime.now() - timedelta(days=days)
            
            # Delete old logs
            db.query(UpdateLogDB).filter(
                UpdateLogDB.completed_at < cutoff_date
            ).delete()
            
            db.commit()
            print(f"✅ Cleaned up data older than {days} days")
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()
    
    def cleanup_logs(self, days: int = 7):
        """Alias for cleanup_old_data - Remove old update logs"""
        self.cleanup_old_data(days=days)
    
    def get_stats(self) -> Dict:
        """Get database statistics"""
        db = self.SessionLocal()
        try:
            stats = {
                'stocks_count': db.query(StockDB).count(),
                'stocks_br_count': db.query(StockDB).filter(StockDB.market == 'BR').count(),
                'stocks_us_count': db.query(StockDB).filter(StockDB.market == 'US').count(),
                'etfs_count': db.query(ETFDB).count(),
                'fiis_count': db.query(FIIDB).count(),
                'total_updates': db.query(UpdateLogDB).count(),
                'last_update': None
            }
            
            # Get most recent update
            last_log = db.query(UpdateLogDB).filter(
                UpdateLogDB.status == 'success',
                UpdateLogDB.records_updated > 0
            ).order_by(
                UpdateLogDB.completed_at.desc()
            ).first()
            
            if last_log:
                stats['last_update'] = last_log.completed_at.isoformat()
            
            return stats
        finally:
            db.close()
    
    # ==================== SYSTEM SETTINGS ====================
    
    def get_setting(self, key: str, default: str = None) -> Optional[str]:
        """Get a system setting by key"""
        db = self.SessionLocal()
        try:
            setting = db.query(SystemSettingsDB).filter(
                SystemSettingsDB.key == key
            ).first()
            return setting.value if setting else default
        finally:
            db.close()
    
    def set_setting(self, key: str, value: str, description: str = None):
        """Set a system setting (create or update)"""
        db = self.SessionLocal()
        try:
            existing = db.query(SystemSettingsDB).filter(
                SystemSettingsDB.key == key
            ).first()
            
            if existing:
                existing.value = value
                if description:
                    existing.description = description
                existing.updated_at = datetime.now()
            else:
                setting = SystemSettingsDB(
                    key=key,
                    value=value,
                    description=description or key,
                    updated_at=datetime.now()
                )
                db.add(setting)
            
            db.commit()
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()
    
    def get_all_settings(self) -> List[Dict]:
        """Get all system settings"""
        db = self.SessionLocal()
        try:
            settings = db.query(SystemSettingsDB).all()
            return [s.to_dict() for s in settings]
        finally:
            db.close()
    
    def init_default_settings(self):
        """Initialize default system settings if they don't exist"""
        defaults = {
            'market_update_interval_minutes': ('60', 'Intervalo de coleta de dados de mercado (minutos)'),
            'flipping_update_interval_days': ('1', 'Intervalo de coleta de dados imobiliarios (dias)'),
            'auto_update_enabled': ('true', 'Habilitar coleta automatica de dados'),
        }
        
        for key, (value, desc) in defaults.items():
            if self.get_setting(key) is None:
                self.set_setting(key, value, desc)
    
    # ==================== FLIPPING CITIES ====================
    
    def get_flipping_cities(self) -> List[Dict]:
        """Get all configured House Flipping cities"""
        db = self.SessionLocal()
        try:
            cities = db.query(FlippingCityDB).filter(
                FlippingCityDB.active == 1
            ).order_by(FlippingCityDB.city).all()
            return [c.to_dict() for c in cities]
        finally:
            db.close()
    
    def add_flipping_city(self, city: str, state: str = None) -> Dict:
        """Add a city for House Flipping data collection"""
        db = self.SessionLocal()
        try:
            existing = db.query(FlippingCityDB).filter(
                FlippingCityDB.city == city
            ).first()
            
            if existing:
                if not existing.active:
                    existing.active = 1
                    db.commit()
                return existing.to_dict()
            
            new_city = FlippingCityDB(
                city=city,
                state=state,
                active=1,
                added_at=datetime.now()
            )
            db.add(new_city)
            db.commit()
            db.refresh(new_city)
            return new_city.to_dict()
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()
    
    def remove_flipping_city(self, city_id: int) -> bool:
        """Remove a city from House Flipping"""
        db = self.SessionLocal()
        try:
            city = db.query(FlippingCityDB).filter(
                FlippingCityDB.id == city_id
            ).first()
            
            if city:
                db.delete(city)
                db.commit()
                return True
            return False
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()
    
    # ==================== FLIPPING LISTINGS (CACHE) ====================

    def save_flipping_listings(self, city: str, results: List[Dict], state: str = None) -> int:
        """Save flipping scan results for a city (replaces old data)"""
        db = self.SessionLocal()
        try:
            city_norm = city.strip().title()

            # Delete old listings for this city
            db.query(FlippingListingDB).filter(
                FlippingListingDB.city == city_norm
            ).delete()

            now = datetime.now()
            new_objects = []
            for r in results:
                new_objects.append(FlippingListingDB(
                    city=city_norm,
                    bairro=r.get('Bairro'),
                    tipo=r.get('Tipo'),
                    imobiliaria=r.get('Imobiliaria'),
                    referencia=r.get('Referencia'),
                    area_m2=r.get('Area (m2)'),
                    valor_total=r.get('Valor Total'),
                    valor_m2=r.get('Valor/m2'),
                    media_setor_m2=r.get('Media Setor (m2)'),
                    desconto_pct=r.get('Dif vs Med (%)'),
                    link=r.get('Link'),
                    regiao=r.get('Regiao'),
                    scraped_at=now,
                ))

            if new_objects:
                db.bulk_save_objects(new_objects)

            # Update last_scraped_at on the city record
            city_record = db.query(FlippingCityDB).filter(
                FlippingCityDB.city == city_norm
            ).first()
            if city_record:
                city_record.last_scraped_at = now
            else:
                # Auto-add city if not tracked yet
                db.add(FlippingCityDB(city=city_norm, state=state, active=1, added_at=now, last_scraped_at=now, last_accessed_at=now))

            db.commit()
            logger.info(f"Saved {len(new_objects)} flipping listings for '{city_norm}'")
            return len(new_objects)
        except Exception as e:
            db.rollback()
            logger.error(f"Error saving flipping listings: {e}", exc_info=True)
            raise
        finally:
            db.close()

    def get_flipping_listings(self, city: str) -> List[Dict]:
        """Get cached flipping listings for a city"""
        db = self.SessionLocal()
        try:
            city_norm = city.strip().title()
            listings = db.query(FlippingListingDB).filter(
                FlippingListingDB.city == city_norm
            ).order_by(FlippingListingDB.desconto_pct.asc()).all()
            return [l.to_dict() for l in listings]
        finally:
            db.close()

    def get_flipping_last_update(self, city: str) -> Optional[datetime]:
        """Get the timestamp of the last scan for a city"""
        db = self.SessionLocal()
        try:
            city_norm = city.strip().title()
            record = db.query(FlippingCityDB).filter(
                FlippingCityDB.city == city_norm
            ).first()
            return record.last_scraped_at if record else None
        finally:
            db.close()

    def get_flipping_stats(self) -> Dict:
        """Get House Flipping aggregate stats: total cities and total listings"""
        db = self.SessionLocal()
        try:
            cities_count = db.query(FlippingCityDB).filter(
                FlippingCityDB.active == 1
            ).count()
            listings_count = db.query(FlippingListingDB).count()
            return {
                "cities_count": cities_count,
                "listings_count": listings_count
            }
        finally:
            db.close()

    def touch_flipping_city(self, city: str):
        """Update last_accessed_at for a city (called on every user scan)"""
        db = self.SessionLocal()
        try:
            city_norm = city.strip().title()
            record = db.query(FlippingCityDB).filter(FlippingCityDB.city == city_norm).first()
            if record:
                record.last_accessed_at = datetime.now()
                db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()

    def cleanup_inactive_flipping_cities(self, days: int = 30):
        """Delete cities (and their listings) not accessed in N days"""
        from sqlalchemy import or_, and_
        db = self.SessionLocal()
        try:
            cutoff = datetime.now() - timedelta(days=days)
            inactive = db.query(FlippingCityDB).filter(
                or_(
                    FlippingCityDB.last_accessed_at < cutoff,
                    and_(FlippingCityDB.last_accessed_at == None, FlippingCityDB.added_at < cutoff)
                )
            ).all()

            for city_record in inactive:
                db.query(FlippingListingDB).filter(FlippingListingDB.city == city_record.city).delete()
                db.delete(city_record)

            db.commit()
            if inactive:
                logger.info(f"Cleaned up {len(inactive)} inactive flipping cities")
            return len(inactive)
        except Exception as e:
            db.rollback()
            logger.error(f"Error cleaning up flipping cities: {e}", exc_info=True)
            return 0
        finally:
            db.close()

    # ==================== INVESTOR PERSONAS ====================

    def get_investors(self) -> List[Dict]:
        """Get all active investor personas"""
        db = self.SessionLocal()
        try:
            personas = db.query(InvestorPersonaDB).filter(
                InvestorPersonaDB.active == 1
            ).order_by(InvestorPersonaDB.name).all()
            return [p.to_dict() for p in personas]
        finally:
            db.close()
    
    def get_investor_by_name(self, name: str) -> Optional[Dict]:
        """Get a single investor persona by name"""
        db = self.SessionLocal()
        try:
            persona = db.query(InvestorPersonaDB).filter(
                InvestorPersonaDB.name == name,
                InvestorPersonaDB.active == 1
            ).first()
            return persona.to_dict() if persona else None
        finally:
            db.close()

    def get_fii_by_ticker(self, ticker: str) -> Optional[Dict]:
        """Get a single FII by ticker"""
        db = self.SessionLocal()
        try:
            fii = db.query(FIIDB).filter(FIIDB.ticker == ticker).first()
            return fii.to_dict() if fii else None
        finally:
            db.close()

    def get_etf_by_ticker(self, ticker: str) -> Optional[Dict]:
        """Get a single ETF by ticker"""
        db = self.SessionLocal()
        try:
            etf = db.query(ETFDB).filter(ETFDB.ticker == ticker).first()
            return etf.to_dict() if etf else None
        finally:
            db.close()

    def add_investor(self, name: str, description: str = None, style_prompt: str = None, voice_id: str = 'pt-BR-AntonioNeural', sources: str = None) -> Dict:
        """Add an investor persona"""
        db = self.SessionLocal()
        try:
            existing = db.query(InvestorPersonaDB).filter(
                InvestorPersonaDB.name == name
            ).first()

            if existing:
                if not existing.active:
                    existing.active = 1
                    db.commit()
                return existing.to_dict()

            new_investor = InvestorPersonaDB(
                name=name,
                description=description,
                style_prompt=style_prompt,
                sources=sources,
                voice_id=voice_id,
                active=1,
                added_at=datetime.now()
            )
            db.add(new_investor)
            db.commit()
            db.refresh(new_investor)
            return new_investor.to_dict()
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()
    
    def remove_investor(self, investor_id: int) -> bool:
        """Remove an investor persona"""
        db = self.SessionLocal()
        try:
            investor = db.query(InvestorPersonaDB).filter(
                InvestorPersonaDB.id == investor_id
            ).first()
            
            if investor:
                db.delete(investor)
                db.commit()
                return True
            return False
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    def update_investor(self, investor_id: int, name: str = None, description: str = None,
                        style_prompt: str = None, voice_id: str = None,
                        sources: str = None) -> Optional[Dict]:
        """Update an existing investor persona"""
        db = self.SessionLocal()
        try:
            investor = db.query(InvestorPersonaDB).filter(
                InvestorPersonaDB.id == investor_id
            ).first()

            if not investor:
                return None

            if name is not None:
                investor.name = name
            if description is not None:
                investor.description = description
            if style_prompt is not None:
                investor.style_prompt = style_prompt
            if voice_id is not None:
                investor.voice_id = voice_id
            if sources is not None:
                investor.sources = sources

            db.commit()
            db.refresh(investor)
            return investor.to_dict()
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    def init_default_investors(self):
        """Initialize default investor personas"""
        defaults = [
            {
                'name': 'Warren Buffett',
                'description': 'O Oraculo de Omaha - Value Investing de longo prazo',
                'style_prompt': 'Atue como Warren Buffett, o mais famoso investidor de valor do mundo. Use sua metodologia: busque empresas com vantagens competitivas duraveis (moats), gestao excelente, e precos abaixo do valor intrinseco. Fale com sabedoria e use suas frases celebres. Priorize o longo prazo e a margem de seguranca. Mencione conceitos como "circulo de competencia", "moat economico" e "compre medo, venda ganancia".',
                'voice_id': 'en-US-GuyNeural'
            },
            {
                'name': 'Luiz Barsi Filho',
                'description': 'O maior investidor individual da B3 - Foco em dividendos',
                'style_prompt': 'Analise os ativos estritamente com a metodologia de Luiz Barsi Filho. Foco absoluto em empresas pagadoras de dividendos consistentes e setores perenes (energia, bancos, saneamento). Seja extremamente frio, direto e profissional na análise dos fundamentos. Vá direto ao ponto. NUNCA use linguagem humanizada, conselhos emocionais ou jargões como "ninguém vai te dar nada de bandeja". Seja um analista técnico impecável.',
                'voice_id': 'pt-BR-AntonioNeural'
            }
        ]
        
        for inv in defaults:
            db = self.SessionLocal()
            try:
                existing = db.query(InvestorPersonaDB).filter(
                    InvestorPersonaDB.name == inv['name']
                ).first()
                if not existing:
                    db.add(InvestorPersonaDB(**inv, active=1, added_at=datetime.now()))
                    db.commit()
            except:
                db.rollback()
            finally:
                db.close()


    # ==================== SUBSCRIPTION PLANS ====================

    def get_plans(self) -> List[Dict]:
        db = self.SessionLocal()
        try:
            plans = db.query(SubscriptionPlanDB).order_by(SubscriptionPlanDB.price.asc()).all()
            return [p.to_dict() for p in plans]
        finally:
            db.close()

    def get_plan_by_id(self, plan_id: int) -> Optional[Dict]:
        db = self.SessionLocal()
        try:
            plan = db.query(SubscriptionPlanDB).filter(SubscriptionPlanDB.id == plan_id).first()
            return plan.to_dict() if plan else None
        finally:
            db.close()

    def get_active_plans(self) -> List[Dict]:
        db = self.SessionLocal()
        try:
            plans = db.query(SubscriptionPlanDB).filter(
                SubscriptionPlanDB.is_active == 1
            ).order_by(SubscriptionPlanDB.price.asc()).all()
            return [p.to_dict() for p in plans]
        finally:
            db.close()

    def add_plan(self, name: str, description: str = '', price: float = 0) -> Dict:
        db = self.SessionLocal()
        try:
            plan = SubscriptionPlanDB(
                name=name, description=description, price=price,
                is_active=1, created_at=datetime.now()
            )
            db.add(plan)
            db.commit()
            db.refresh(plan)
            return plan.to_dict()
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    def update_plan(self, plan_id: int, **kwargs) -> Optional[Dict]:
        db = self.SessionLocal()
        try:
            plan = db.query(SubscriptionPlanDB).filter(SubscriptionPlanDB.id == plan_id).first()
            if not plan:
                return None
            for k, v in kwargs.items():
                if hasattr(plan, k) and v is not None:
                    setattr(plan, k, v)
            db.commit()
            db.refresh(plan)
            return plan.to_dict()
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    def remove_plan(self, plan_id: int) -> bool:
        db = self.SessionLocal()
        try:
            plan = db.query(SubscriptionPlanDB).filter(SubscriptionPlanDB.id == plan_id).first()
            if not plan:
                return False
            db.delete(plan)
            db.commit()
            return True
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    # ==================== PROMO CODES ====================

    def get_promo_codes(self) -> List[Dict]:
        db = self.SessionLocal()
        try:
            codes = db.query(PromoCodeDB).order_by(PromoCodeDB.created_at.desc()).all()
            return [c.to_dict() for c in codes]
        finally:
            db.close()

    def add_promo_code(self, code: str, discount_pct: float) -> Dict:
        db = self.SessionLocal()
        try:
            promo = PromoCodeDB(
                code=code.upper().strip(), discount_pct=discount_pct,
                is_active=1, created_at=datetime.now()
            )
            db.add(promo)
            db.commit()
            db.refresh(promo)
            return promo.to_dict()
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    def remove_promo_code(self, promo_id: int) -> bool:
        db = self.SessionLocal()
        try:
            promo = db.query(PromoCodeDB).filter(PromoCodeDB.id == promo_id).first()
            if not promo:
                return False
            db.delete(promo)
            db.commit()
            return True
        except Exception as e:
            db.rollback()
            raise e
        finally:
            db.close()

    def validate_promo_code(self, code: str) -> Optional[Dict]:
        db = self.SessionLocal()
        try:
            promo = db.query(PromoCodeDB).filter(
                PromoCodeDB.code == code.upper().strip(),
                PromoCodeDB.is_active == 1
            ).first()
            return promo.to_dict() if promo else None
        finally:
            db.close()

    def init_default_plan(self):
        """Ensure a Free plan exists"""
        db = self.SessionLocal()
        try:
            existing = db.query(SubscriptionPlanDB).filter(
                SubscriptionPlanDB.name == 'Free'
            ).first()
            if not existing:
                db.add(SubscriptionPlanDB(
                    name='Free', description='Acesso basico a plataforma. Sem analises de IA e sem escolha de investidor.',
                    price=0, is_active=1, created_at=datetime.now()
                ))
                db.commit()
        except:
            db.rollback()
        finally:
            db.close()


# Global instance
db_manager = DatabaseManager()
