
"""
SCOPE3 - Database Queries for Supabase
User authentication, Google OAuth, wallets and assets.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta, timezone

from .connection import (
    get_supabase_client,
    get_supabase_admin_client
)

from .models import (
    User,
    UserCreate,
    Wallet,
    WalletCreate,
    Asset,
    AssetCreate,
    AssetUpdate
)

import bcrypt
import logging
import secrets
import json


logger = logging.getLogger(__name__)


# ============================================
# USER QUERIES
# ============================================

class UserQueries:
    """User-related database operations."""

    @staticmethod
    def create_user(
        user_data: UserCreate
    ) -> tuple[bool, str]:

        """Create a new user."""

        try:
            supabase = get_supabase_admin_client()

            # Check username
            existing_username = (
                supabase.table('users')
                .select('id')
                .eq('username', user_data.username)
                .execute()
            )

            if existing_username.data:
                return False, "Nome de usuário já está em uso"

            # Check email
            existing_email = (
                supabase.table('users')
                .select('id')
                .eq('email', user_data.email)
                .execute()
            )

            if existing_email.data:
                return False, "Email já está cadastrado"

            # Validate bcrypt password length
            if len(user_data.password.encode("utf-8")) > 72:
                return False, "A senha deve ter no máximo 72 bytes"

            # Hash password
            hashed_password = bcrypt.hashpw(
                user_data.password.encode('utf-8'),
                bcrypt.gensalt()
            ).decode('utf-8')

            # Create user with default Free plan
            result = supabase.table('users').insert({
                'username': user_data.username,
                'email': user_data.email,
                'password_hash': hashed_password,
                'plan_name': 'Free',
                'created_at': datetime.now(
                    timezone.utc
                ).isoformat()
            }).execute()

            return True, "Usuário criado com sucesso"

        except Exception as e:

            error_msg = str(e)

            if 'duplicate key' in error_msg.lower():

                if 'users_email_key' in error_msg:
                    return False, "Email já está cadastrado"

                elif 'users_username_key' in error_msg:
                    return False, "Nome de usuário já está em uso"

                else:
                    return False, "Usuário ou email já existe"

            logger.error(
                "Falha no cadastro de usuário"
            )

            return False, (
                "Não foi possível criar o usuário. "
                "Tente novamente."
            )


    # ========================================
    # STANDARD LOGIN
    # ========================================

    @staticmethod
    def verify_user(
        username_or_email: str,
        password: str
    ) -> Optional[Dict[str, Any]]:

        """Verify username/email and password."""

        try:
            supabase = get_supabase_admin_client()

            if len(password.encode("utf-8")) > 72:
                return None

            # Find by username
            result = (
                supabase.table('users')
                .select('*')
                .eq('username', username_or_email)
                .execute()
            )

            # Find by email
            if not result.data:

                result = (
                    supabase.table('users')
                    .select('*')
                    .eq('email', username_or_email)
                    .execute()
                )

            if len(result.data or []) != 1:
                return None

            user = result.data[0]

            password_hash = user.get('password_hash')

            if not password_hash:
                return None

            if bcrypt.checkpw(
                password.encode('utf-8'),
                password_hash.encode('utf-8')
            ):

                return {
                    k: v for k, v in user.items()
                    if k != 'password_hash'
                }

            return None

        except Exception:

            logger.error(
                "Falha na verificação de credenciais"
            )

            return None


    # ========================================
    # GET AUTHENTICATED USER
    # ========================================

    @staticmethod
    def get_user_by_id(
        user_id: int
    ) -> Optional[Dict[str, Any]]:

        """Get user by ID."""

        try:

            if user_id is None:
                return None

            supabase = get_supabase_admin_client()

            result = (
                supabase.table('users')
                .select('*')
                .eq('id', user_id)
                .execute()
            )

            if result.data:

                user = result.data[0]

                if not user.get('plan_name'):
                    user['plan_name'] = 'Free'

                return {
                    k: v for k, v in user.items()
                    if k != 'password_hash'
                }

            return None

        except Exception:

            logger.error(
                "Falha na consulta de usuário"
            )

            return None


    # ========================================
    # SUBSCRIPTION PLAN
    # ========================================

    @staticmethod
    def update_user_plan(
        user_id,
        plan_name: str
    ) -> bool:

        """Update user's subscription plan."""

        try:

            supabase = get_supabase_client()

            if not supabase:

                logger.error(
                    "[update_user_plan] "
                    "No Supabase client available"
                )

                return False

            logger.info(
                "[update_user_plan] "
                "Attempting plan update"
            )

            # Verify user exists
            verify = (
                supabase.table('users')
                .select('*')
                .eq('id', user_id)
                .execute()
            )

            if not verify.data:

                logger.error(
                    "[update_user_plan] User not found"
                )

                return False

            current_user = verify.data[0]

            if 'plan_name' not in current_user:

                logger.error(
                    "[update_user_plan] "
                    "Column plan_name not found"
                )

                return False

            # Standard update
            try:

                result = (
                    supabase.table('users')
                    .update({
                        'plan_name': plan_name
                    })
                    .eq('id', user_id)
                    .execute()
                )

                if result.data:

                    logger.info(
                        "[update_user_plan] SUCCESS"
                    )

                    return True

                logger.warning(
                    "[update_user_plan] "
                    "Update returned zero rows"
                )

            except Exception:

                logger.error(
                    "[update_user_plan] UPDATE failed"
                )

                # Preserve existing RPC fallback
                try:

                    rpc_result = supabase.rpc(
                        'update_user_plan',
                        {
                            'p_user_id': user_id,
                            'p_plan_name': plan_name
                        }
                    ).execute()

                    if rpc_result.data:

                        logger.info(
                            "[update_user_plan] "
                            "SUCCESS via RPC"
                        )

                        return True

                except Exception:

                    logger.warning(
                        "[update_user_plan] "
                        "RPC not available"
                    )

            return False

        except Exception:

            logger.error(
                "[update_user_plan] EXCEPTION"
            )

            return False


    # ========================================
    # GOOGLE OAUTH
    # ========================================

    @staticmethod
    def login_google_user(
        email: str,
        google_id: str
    ) -> Optional[Dict[str, Any]]:

        """
        Login or create a Google OAuth user.

        This function must only be called after
        successful Google identity verification
        in routes/auth.py.

        SECURITY:
        - Uses server-side privileged client.
        - Identifies users by Google subject ID.
        - Does not automatically link local accounts.
        - Never returns password hashes.
        - Preserves existing subscription plans.
        """

        try:

            # Validate input
            if not isinstance(email, str):
                return None

            if not isinstance(google_id, str):
                return None

            email = email.strip()
            google_id = google_id.strip()

            if not email or '@' not in email:
                return None

            if not google_id:
                return None

            if len(email) > 254:
                return None

            if len(google_id) > 255:
                return None

            # Privileged backend connection
            supabase = get_supabase_admin_client()

            # ====================================
            # 1. Find existing Google account
            # ====================================

            result = (
                supabase.table('users')
                .select('*')
                .eq('google_id', google_id)
                .execute()
            )

            if len(result.data or []) > 1:

                logger.error(
                    "Google OAuth: duplicate identity"
                )

                return None

            if result.data:

                user = result.data[0]

                if not user.get('plan_name'):
                    user['plan_name'] = 'Free'

                logger.info(
                    "Google OAuth: existing user authenticated"
                )

                return {
                    k: v for k, v in user.items()
                    if k != 'password_hash'
                }

            # ====================================
            # 2. Check existing email
            # ====================================

            existing_email = (
                supabase.table('users')
                .select('id, google_id')
                .eq('email', email)
                .execute()
            )

            if not existing_email.data:

                existing_email = (
                    supabase.table('users')
                    .select('id, google_id')
                    .eq('email', email.lower())
                    .execute()
                )

            if existing_email.data:

                # Do not automatically link existing accounts.
                # Account linking requires authenticated approval.

                logger.warning(
                    "Google OAuth: account linking required"
                )

                return None

            # ====================================
            # 3. Generate unique username
            # ====================================

            base_username = email.split('@')[0][:40]

            username = base_username

            for attempt in range(10):

                existing_username = (
                    supabase.table('users')
                    .select('id')
                    .eq('username', username)
                    .execute()
                )

                if not existing_username.data:
                    break

                username = (
                    base_username
                    + "_"
                    + secrets.token_hex(4)
                )

            else:

                logger.error(
                    "Google OAuth: username generation failed"
                )

                return None

            # ====================================
            # 4. Create new Google account
            # ====================================

            result = supabase.table('users').insert({

                'username': username,

                'email': email.lower(),

                'google_id': google_id,

                'plan_name': 'Free',

                'created_at': datetime.now(
                    timezone.utc
                ).isoformat()

            }).execute()

            if not result.data:

                logger.error(
                    "Google OAuth: user creation returned no data"
                )

                return None

            user = result.data[0]

            logger.info(
                "Google OAuth: new user created successfully"
            )

            return {
                k: v for k, v in user.items()
                if k != 'password_hash'
            }

        except Exception as exc:

            error_code = getattr(
                exc,
                "code",
                "unknown"
            )

            logger.error(
                "Google OAuth database failure: "
                "type=%s code=%s",
                type(exc).__name__,
                error_code
            )

            return None


# ============================================
# WALLET QUERIES
# ============================================

# Wallet access is server-side only. Every operation is scoped to the authenticated user.
from sqlalchemy import text
from decimal import Decimal, InvalidOperation
from datetime import date
from zoneinfo import ZoneInfo
import re

def _wallet_engine():
    from .db_manager import engine
    return engine

def _today():
    return datetime.now(ZoneInfo("America/Sao_Paulo")).date()

def _lock_user(conn, uid):
    conn.execute(text("SELECT pg_advisory_xact_lock(573219, CAST(:uid AS integer))"), {"uid":uid})

def _valid_name(name):
    return isinstance(name,str) and 1<=len(name)<=60 and not any(ord(c)<32 or ord(c) in (34,38,39,60,62,92) for c in name)

def _amount(value):
    n=Decimal(str(value))
    if not n.is_finite() or not 0<n<Decimal("1000000000000"):
        raise ValueError("Valor inválido")
    return n

def _event(conn,wid,ticker,qty,kind,day=None):
    conn.execute(text("""INSERT INTO scope3_market_internal.wallet_position_events
        (wallet_id,ticker,effective_date,quantity,event_type) VALUES(:w,:t,:d,:q,:k)"""),
        {"w":wid,"t":ticker,"d":day or _today(),"q":qty,"k":kind})

class WalletQueries:
    @staticmethod
    def get_wallets(user_id):
        with _wallet_engine().begin() as conn:
            _lock_user(conn,user_id)
            conn.execute(text("""INSERT INTO public.wallets(user_id,name) VALUES(:uid,'Principal')
                ON CONFLICT(user_id,name) DO NOTHING"""),{"uid":user_id})
            return [dict(r) for r in conn.execute(text("""SELECT id,name,created_at::text AS created_at FROM public.wallets
                WHERE user_id=:uid ORDER BY (name='Principal') DESC,id"""),{"uid":user_id}).mappings()]

    @staticmethod
    def create_wallet(user_id,name):
        name=name.strip()
        if not _valid_name(name):
            return False,"Nome inválido (até 60 caracteres)"
        try:
            with _wallet_engine().begin() as conn:
                _lock_user(conn,user_id)
                conn.execute(text("""INSERT INTO public.wallets(user_id,name) VALUES(:uid,:name)
                    ON CONFLICT(user_id,name) DO NOTHING"""),{"uid":user_id,"name":name})
            return True,"Carteira criada"
        except Exception:
            logger.exception("Wallet creation failed")
            return False,"Não foi possível criar a carteira"

    @staticmethod
    def delete_wallet(user_id,wallet_id):
        try:
            with _wallet_engine().begin() as conn:
                _lock_user(conn,user_id)
                w=conn.execute(text("SELECT id,name FROM public.wallets WHERE id=:w AND user_id=:uid FOR UPDATE"),{"w":wallet_id,"uid":user_id}).mappings().first()
                if not w or w["name"]=="Principal":
                    return False,"Carteira Principal não pode ser excluída"
                conn.execute(text("DELETE FROM public.assets WHERE wallet_id=:w"),{"w":wallet_id})
                conn.execute(text("DELETE FROM public.wallets WHERE id=:w AND user_id=:uid"),{"w":wallet_id,"uid":user_id})
            return True,"Carteira excluída"
        except Exception:
            logger.exception("Wallet deletion failed")
            return False,"Não foi possível excluir a carteira"

class AssetQueries:
    @staticmethod
    def get_portfolio(user_id,wallet_id=None):
        with _wallet_engine().connect() as conn:
            return [dict(r) for r in conn.execute(text("""SELECT a.id,a.wallet_id,a.ticker,a.quantity,a.avg_price,
                a.created_at::text AS created_at,a.updated_at::text AS updated_at
                FROM public.assets a JOIN public.wallets w ON w.id=a.wallet_id
                WHERE w.user_id=:uid AND (CAST(:w AS integer) IS NULL OR a.wallet_id=:w)
                ORDER BY a.wallet_id,a.ticker"""),{"uid":user_id,"w":wallet_id}).mappings()]

    @staticmethod
    def add_to_wallet(user_id,ticker,quantity,price,wallet_id=None,metadata=None,purchase_date=None):
        try:
            ticker=ticker.strip().upper()
            if not re.fullmatch(r"[A-Z0-9.\-]{1,16}",ticker):
                raise ValueError("Ticker inválido")
            qty,price=_amount(quantity),_amount(price)
            day=date.fromisoformat(purchase_date) if purchase_date else _today()
            if day>_today():
                raise ValueError("Data futura")
            with _wallet_engine().begin() as conn:
                _lock_user(conn,user_id)
                if not wallet_id:
                    conn.execute(text("INSERT INTO public.wallets(user_id,name) VALUES(:uid,'Principal') ON CONFLICT(user_id,name) DO NOTHING"),{"uid":user_id})
                    wallet_id=conn.execute(text("SELECT id FROM public.wallets WHERE user_id=:uid AND name='Principal'"),{"uid":user_id}).scalar_one()
                if not conn.execute(text("SELECT id FROM public.wallets WHERE id=:w AND user_id=:uid FOR UPDATE"),{"w":wallet_id,"uid":user_id}).scalar():
                    return False,"Carteira não encontrada"
                old=conn.execute(text("SELECT id,quantity,avg_price FROM public.assets WHERE wallet_id=:w AND ticker=:t FOR UPDATE"),{"w":wallet_id,"t":ticker}).mappings().first()
                if old:
                    newqty=old["quantity"]+qty
                    avg=(old["quantity"]*old["avg_price"]+qty*price)/newqty
                    conn.execute(text("UPDATE public.assets SET quantity=:q,avg_price=:p,updated_at=now() WHERE id=:id"),{"q":newqty,"p":avg,"id":old["id"]})
                else:
                    newqty=qty
                    conn.execute(text("INSERT INTO public.assets(wallet_id,ticker,quantity,avg_price,created_at) VALUES(:w,:t,:q,:p,:d)"),{"w":wallet_id,"t":ticker,"q":qty,"p":price,"d":day})
                # A position snapshot represents when the change was recorded. Backdated
                # changes to existing positions cannot reconstruct prior holdings.
                _event(conn,wallet_id,ticker,newqty,"BUY",_today() if old else day)
            return True,f"{ticker} adicionado à carteira"
        except (ValueError,InvalidOperation,TypeError):
            return False,"Ticker, data, quantidade ou preço inválido"
        except Exception:
            logger.exception("Wallet asset addition failed")
            return False,"Não foi possível adicionar o ativo"

    @staticmethod
    def update_asset(user_id,ticker,quantity,price,wallet_id=None):
        return AssetQueries._change(user_id,ticker,wallet_id,quantity,price,False)

    @staticmethod
    def remove_asset(user_id,ticker,wallet_id=None):
        return AssetQueries._change(user_id,ticker,wallet_id,None,None,True)

    @staticmethod
    def _change(user_id,ticker,wallet_id,quantity,price,remove):
        try:
            with _wallet_engine().begin() as conn:
                _lock_user(conn,user_id)
                rows=conn.execute(text("""SELECT a.id,a.wallet_id FROM public.assets a JOIN public.wallets w ON w.id=a.wallet_id
                    WHERE w.user_id=:uid AND a.ticker=:t AND (CAST(:w AS integer) IS NULL OR a.wallet_id=:w) FOR UPDATE OF a"""),
                    {"uid":user_id,"t":ticker,"w":wallet_id}).mappings().all()
                if len(rows)!=1:
                    return False,"Selecione a carteira específica"
                row=rows[0]
                if remove:
                    conn.execute(text("DELETE FROM public.assets WHERE id=:id"),{"id":row["id"]})
                    _event(conn,row["wallet_id"],ticker,0,"REMOVE")
                else:
                    qty,p=_amount(quantity),_amount(price)
                    conn.execute(text("UPDATE public.assets SET quantity=:q,avg_price=:p,updated_at=now() WHERE id=:id"),{"q":qty,"p":p,"id":row["id"]})
                    _event(conn,row["wallet_id"],ticker,qty,"EDIT")
            return True,"Ativo atualizado"
        except (ValueError,InvalidOperation,TypeError):
            return False,"Quantidade ou preço inválido"
        except Exception:
            logger.exception("Wallet asset change failed")
            return False,"Não foi possível alterar o ativo"
