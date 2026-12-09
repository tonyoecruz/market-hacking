
"""
SCOPE3 - SQLAlchemy ORM Models

Market Data, Data Quality, Data Provenance,
System Settings, House Flipping,
Subscription Plans and Investor Personas.
"""

from sqlalchemy import (
    Column,
    Integer,
    String,
    Float,
    DateTime,
    Text,
    UniqueConstraint
)

from sqlalchemy.orm import declarative_base
from sqlalchemy.sql import func


Base = declarative_base()


# ============================================
# DATA QUALITY HELPERS
# ============================================

def serialize_datetime(value):

    if value is None:
        return None

    return value.isoformat()


class PriceQualityMixin:
    """
    Price provenance and freshness metadata.

    price_as_of:
        Actual timestamp reported by the provider.

    price_fetched_at:
        Timestamp when SCOPE3 retrieved the data.

    price_source:
        Financial data provider.
    """

    price_as_of = Column(
        DateTime(timezone=True),
        nullable=True
    )

    price_fetched_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    price_source = Column(
        String(100),
        nullable=True
    )

    def price_quality_dict(self):

        return {

            'price_as_of': serialize_datetime(
                self.price_as_of
            ),

            'price_fetched_at': serialize_datetime(
                self.price_fetched_at
            ),

            'price_source': self.price_source

        }


class FundamentalsQualityMixin:
    """
    Financial fundamentals provenance.

    Unknown dates must remain NULL.
    Never substitute collection timestamps
    for actual financial reference dates.
    """

    fundamentals_as_of = Column(
        DateTime(timezone=True),
        nullable=True
    )

    fundamentals_fetched_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    fundamentals_source = Column(
        String(100),
        nullable=True
    )

    ranking_calculated_at = Column(
        DateTime(timezone=True),
        nullable=True
    )

    def fundamentals_quality_dict(self):

        return {

            'fundamentals_as_of': serialize_datetime(
                self.fundamentals_as_of
            ),

            'fundamentals_fetched_at': serialize_datetime(
                self.fundamentals_fetched_at
            ),

            'fundamentals_source': (
                self.fundamentals_source
            ),

            'ranking_calculated_at': serialize_datetime(
                self.ranking_calculated_at
            )

        }


# ============================================
# STOCKS
# ============================================

class StockDB(
    PriceQualityMixin,
    FundamentalsQualityMixin,
    Base
):

    """Brazilian and US stocks."""

    __tablename__ = 'stocks'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    ticker = Column(
        String(20),
        nullable=False
    )

    market = Column(
        String(50),
        nullable=False
    )

    empresa = Column(String(200))
    setor = Column(String(100))

    # Price and valuation
    price = Column(Float)
    lpa = Column(Float)
    vpa = Column(Float)
    pl = Column(Float)
    pvp = Column(Float)
    roic = Column(Float)
    ev_ebit = Column(Float)
    dy = Column(Float)

    liquidezmediadiaria = Column(Float)
    div_pat = Column(Float)

    # Ranking and valuation calculations
    valor_justo = Column(Float)
    margem = Column(Float)
    magic_rank = Column(Float)

    # Growth and liquidity
    cagr_lucros = Column(Float)
    liq_corrente = Column(Float)

    # Hybrid Screener V2.0
    roe = Column(Float)
    roa = Column(Float)
    margem_liquida = Column(Float)
    ev_ebitda = Column(Float)
    payout = Column(Float)
    valor_mercado = Column(Float)

    # Legacy database field.
    # Metric definition must be validated
    # before using it in financial rankings.
    div_liq_ebitda = Column(Float)

    # Full StatusInvest fields
    p_ebit = Column(Float)
    p_sr = Column(Float)
    peg_ratio = Column(Float)
    p_ativo = Column(Float)
    p_capital_giro = Column(Float)
    p_ativo_circulante = Column(Float)
    giro_ativos = Column(Float)
    margem_bruta = Column(Float)
    margem_ebit = Column(Float)
    pl_ativo = Column(Float)
    passivo_ativo = Column(Float)
    cagr_receitas = Column(Float)
    queda_maximo = Column(Float)

    # Database write timestamp.
    # NOT the actual market quote timestamp.
    updated_at = Column(
        DateTime,
        default=func.now(),
        onupdate=func.now()
    )

    __table_args__ = (

        UniqueConstraint(
            'ticker',
            'market',
            name='uix_ticker_market'
        ),

    )

    def to_dict(self):

        result = {

            'ticker': self.ticker,
            'market': self.market,
            'empresa': self.empresa,
            'setor': self.setor,
            'price': self.price,
            'lpa': self.lpa,
            'vpa': self.vpa,
            'pl': self.pl,
            'pvp': self.pvp,
            'roic': self.roic,
            'ev_ebit': self.ev_ebit,
            'dy': self.dy,

            'liquidezmediadiaria': (
                self.liquidezmediadiaria
            ),

            'div_pat': self.div_pat,
            'valor_justo': self.valor_justo,
            'margem': self.margem,
            'magic_rank': self.magic_rank,
            'cagr_lucros': self.cagr_lucros,
            'liq_corrente': self.liq_corrente,
            'roe': self.roe,
            'roa': self.roa,
            'margem_liquida': self.margem_liquida,
            'ev_ebitda': self.ev_ebitda,
            'payout': self.payout,
            'valor_mercado': self.valor_mercado,
            'div_liq_ebitda': self.div_liq_ebitda,
            'p_ebit': self.p_ebit,
            'p_sr': self.p_sr,
            'peg_ratio': self.peg_ratio,
            'p_ativo': self.p_ativo,
            'p_capital_giro': self.p_capital_giro,

            'p_ativo_circulante': (
                self.p_ativo_circulante
            ),

            'giro_ativos': self.giro_ativos,
            'margem_bruta': self.margem_bruta,
            'margem_ebit': self.margem_ebit,
            'pl_ativo': self.pl_ativo,
            'passivo_ativo': self.passivo_ativo,
            'cagr_receitas': self.cagr_receitas,
            'queda_maximo': self.queda_maximo,

            'updated_at': serialize_datetime(
                self.updated_at
            )

        }

        result.update(
            self.price_quality_dict()
        )

        result.update(
            self.fundamentals_quality_dict()
        )

        return result


# ============================================
# ETFs
# ============================================

class ETFDB(
    PriceQualityMixin,
    Base
):

    """Brazilian and US ETFs."""

    __tablename__ = 'etfs'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    ticker = Column(
        String(20),
        nullable=False,
        unique=True
    )

    market = Column(
        String(50),
        nullable=False
    )

    empresa = Column(String(200))
    price = Column(Float)
    liquidezmediadiaria = Column(Float)

    updated_at = Column(
        DateTime,
        default=func.now(),
        onupdate=func.now()
    )

    def to_dict(self):

        result = {

            'ticker': self.ticker,
            'market': self.market,
            'empresa': self.empresa,
            'price': self.price,

            'liquidezmediadiaria': (
                self.liquidezmediadiaria
            ),

            'updated_at': serialize_datetime(
                self.updated_at
            )

        }

        result.update(
            self.price_quality_dict()
        )

        return result


# ============================================
# FIIs
# ============================================

class FIIDB(
    PriceQualityMixin,
    FundamentalsQualityMixin,
    Base
):

    """Real Estate Investment Funds."""

    __tablename__ = 'fiis'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    ticker = Column(
        String(20),
        nullable=False,
        unique=True
    )

    market = Column(
        String(50),
        nullable=False
    )

    empresa = Column(String(200))
    segmento = Column(String(100))

    price = Column(Float)
    dy = Column(Float)
    pvp = Column(Float)

    liquidezmediadiaria = Column(Float)

    updated_at = Column(
        DateTime,
        default=func.now(),
        onupdate=func.now()
    )

    def to_dict(self):

        result = {

            'ticker': self.ticker,
            'market': self.market,
            'empresa': self.empresa,
            'segmento': self.segmento,
            'price': self.price,
            'dy': self.dy,
            'pvp': self.pvp,

            'liquidezmediadiaria': (
                self.liquidezmediadiaria
            ),

            'updated_at': serialize_datetime(
                self.updated_at
            )

        }

        result.update(
            self.price_quality_dict()
        )

        result.update(
            self.fundamentals_quality_dict()
        )

        return result


# ============================================
# UPDATE LOGS
# ============================================

class UpdateLogDB(Base):

    """Market data update tracking."""

    __tablename__ = 'update_logs'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    asset_type = Column(
        String(20),
        nullable=False
    )

    market = Column(String(50))

    # success, error or partial
    status = Column(
        String(20),
        nullable=False
    )

    records_updated = Column(Integer)
    error_message = Column(Text)
    started_at = Column(DateTime)
    completed_at = Column(DateTime)
    duration_seconds = Column(Integer)

    def to_dict(self):

        return {

            'id': self.id,
            'asset_type': self.asset_type,
            'market': self.market,
            'status': self.status,

            'records_updated': (
                self.records_updated
            ),

            'error_message': self.error_message,

            'started_at': serialize_datetime(
                self.started_at
            ),

            'completed_at': serialize_datetime(
                self.completed_at
            ),

            'duration_seconds': (
                self.duration_seconds
            )

        }


# ============================================
# SYSTEM SETTINGS
# ============================================

class SystemSettingsDB(Base):

    """Persistent system settings."""

    __tablename__ = 'system_settings'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    key = Column(
        String(100),
        nullable=False,
        unique=True
    )

    value = Column(
        String(500),
        nullable=False
    )

    description = Column(String(500))

    updated_at = Column(
        DateTime,
        default=func.now(),
        onupdate=func.now()
    )

    def to_dict(self):

        return {

            'key': self.key,
            'value': self.value,
            'description': self.description,

            'updated_at': serialize_datetime(
                self.updated_at
            )

        }


# ============================================
# HOUSE FLIPPING CITIES
# ============================================

class FlippingCityDB(Base):

    """House Flipping monitored cities."""

    __tablename__ = 'flipping_cities'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    city = Column(
        String(200),
        nullable=False,
        unique=True
    )

    state = Column(String(50))

    active = Column(
        Integer,
        default=1
    )

    added_at = Column(
        DateTime,
        default=func.now()
    )

    last_scraped_at = Column(
        DateTime,
        nullable=True
    )

    last_accessed_at = Column(
        DateTime,
        nullable=True
    )

    def to_dict(self):

        return {

            'id': self.id,
            'city': self.city,
            'state': self.state,
            'active': bool(self.active),

            'added_at': serialize_datetime(
                self.added_at
            ),

            'last_scraped_at': serialize_datetime(
                self.last_scraped_at
            ),

            'last_accessed_at': serialize_datetime(
                self.last_accessed_at
            )

        }


# ============================================
# HOUSE FLIPPING LISTINGS
# ============================================

class FlippingListingDB(Base):

    """Cached real estate listings."""

    __tablename__ = 'flipping_listings'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    city = Column(
        String(200),
        nullable=False,
        index=True
    )

    bairro = Column(String(200))
    tipo = Column(String(100))
    imobiliaria = Column(String(300))
    referencia = Column(String(200))

    area_m2 = Column(Float)
    valor_total = Column(Float)
    valor_m2 = Column(Float)
    media_setor_m2 = Column(Float)
    desconto_pct = Column(Float)

    link = Column(String(500))

    regiao = Column(
        String(50),
        nullable=True
    )

    scraped_at = Column(
        DateTime,
        default=func.now()
    )

    def to_dict(self):

        return {

            'Cidade': self.city,
            'Bairro': self.bairro or 'N/A',
            'Tipo': self.tipo or 'Outro',
            'Imobiliaria': self.imobiliaria or '',
            'Referencia': self.referencia or '',

            'Area (m2)': self.area_m2,
            'Valor Total': self.valor_total,
            'Valor/m2': self.valor_m2,

            'Media Setor (m2)': (
                self.media_setor_m2
            ),

            'Dif vs Med (%)': self.desconto_pct,

            'Link': self.link or '',
            'Regiao': self.regiao or ''

        }


# ============================================
# SUBSCRIPTION PLANS
# ============================================

class SubscriptionPlanDB(Base):

    """Subscription plans."""

    __tablename__ = 'subscription_plans'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    name = Column(
        String(100),
        nullable=False,
        unique=True
    )

    description = Column(Text)

    price = Column(
        Float,
        nullable=False,
        default=0
    )

    is_active = Column(
        Integer,
        default=1
    )

    created_at = Column(
        DateTime,
        default=func.now()
    )

    def to_dict(self):

        return {

            'id': self.id,
            'name': self.name,
            'description': self.description,
            'price': self.price,
            'is_active': bool(self.is_active),

            'created_at': serialize_datetime(
                self.created_at
            )

        }


# ============================================
# PROMOTIONAL CODES
# ============================================

class PromoCodeDB(Base):

    """Promotional discount codes."""

    __tablename__ = 'promo_codes'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    code = Column(
        String(50),
        nullable=False,
        unique=True
    )

    discount_pct = Column(
        Float,
        nullable=False,
        default=0
    )

    is_active = Column(
        Integer,
        default=1
    )

    created_at = Column(
        DateTime,
        default=func.now()
    )

    def to_dict(self):

        return {

            'id': self.id,
            'code': self.code,
            'discount_pct': self.discount_pct,
            'is_active': bool(self.is_active),

            'created_at': serialize_datetime(
                self.created_at
            )

        }


# ============================================
# INVESTOR PERSONAS
# ============================================

class InvestorPersonaDB(Base):

    """Investor analysis personas."""

    __tablename__ = 'investor_personas'

    id = Column(
        Integer,
        primary_key=True,
        autoincrement=True
    )

    name = Column(
        String(200),
        nullable=False,
        unique=True
    )

    description = Column(String(500))
    style_prompt = Column(Text)
    sources = Column(Text)

    voice_id = Column(
        String(100),
        default='pt-BR-AntonioNeural'
    )

    active = Column(
        Integer,
        default=1
    )

    added_at = Column(
        DateTime,
        default=func.now()
    )

    def to_dict(self):

        return {

            'id': self.id,
            'name': self.name,
            'description': self.description,
            'style_prompt': self.style_prompt,
            'sources': self.sources,
            'voice_id': self.voice_id,
            'active': bool(self.active),

            'added_at': serialize_datetime(
                self.added_at
            )

        }
