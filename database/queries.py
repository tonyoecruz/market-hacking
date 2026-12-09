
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

class WalletQueries:
    """Wallet-related database operations."""

    @staticmethod
    def get_wallets(
        user_id: int
    ) -> List[Dict[str, Any]]:

        """Get all wallets for a user."""

        try:

            supabase = get_supabase_client()

            result = (
                supabase.table('wallets')
                .select('*')
                .eq('user_id', user_id)
                .execute()
            )

            return result.data if result.data else []

        except Exception as e:

            print(f"Error getting wallets: {e}")

            return []


    @staticmethod
    def create_wallet(
        user_id: int,
        name: str
    ) -> tuple[bool, str]:

        """Create a new wallet."""

        try:

            supabase = get_supabase_client()

            result = supabase.table('wallets').insert({

                'user_id': user_id,

                'name': name,

                'created_at': datetime.now(
                    timezone.utc
                ).isoformat()

            }).execute()

            return True, "Carteira criada com sucesso"

        except Exception as e:

            return False, (
                f"Erro ao criar carteira: {str(e)}"
            )


    @staticmethod
    def delete_wallet(
        user_id: int,
        wallet_id: int
    ) -> tuple[bool, str]:

        """Delete a wallet and all its assets."""

        try:

            supabase = get_supabase_client()

            # Verify wallet ownership
            wallet = (
                supabase.table('wallets')
                .select('id')
                .eq('id', wallet_id)
                .eq('user_id', user_id)
                .execute()
            )

            if not wallet.data:

                return False, "Carteira nao encontrada"

            # Delete wallet assets
            supabase.table('assets').delete().eq(
                'wallet_id', wallet_id
            ).execute()

            # Delete wallet
            supabase.table('wallets').delete().eq(
                'id', wallet_id
            ).eq(
                'user_id', user_id
            ).execute()

            return True, "Carteira excluida com sucesso"

        except Exception as e:

            return False, (
                f"Erro ao excluir carteira: {str(e)}"
            )


# ============================================
# ASSET QUERIES
# ============================================

class AssetQueries:
    """Asset-related database operations."""

    @staticmethod
    def get_portfolio(
        user_id: int,
        wallet_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:

        """Get user's portfolio."""

        try:

            supabase = get_supabase_client()

            query = supabase.table('assets').select(
                '*, wallets!inner(user_id, name)'
            ).eq(
                'wallets.user_id', user_id
            )

            if wallet_id:

                query = query.eq(
                    'wallet_id', wallet_id
                )

            result = query.execute()

            return result.data if result.data else []

        except Exception as e:

            print(f"Error getting portfolio: {e}")

            return []


    @staticmethod
    def add_to_wallet(
        user_id: int,
        ticker: str,
        quantity: float,
        price: float,
        wallet_id: int,
        metadata: Dict[str, Any] = None
    ) -> tuple[bool, str]:

        """Add or update asset in wallet."""

        try:

            supabase = get_supabase_client()

            # Verify wallet ownership before modification
            wallet = (
                supabase.table('wallets')
                .select('id')
                .eq('id', wallet_id)
                .eq('user_id', user_id)
                .execute()
            )

            if not wallet.data:
                return False, "Carteira não encontrada"

            ticker = ticker.strip().upper()

            # Check existing asset
            result = (
                supabase.table('assets')
                .select('*')
                .eq('wallet_id', wallet_id)
                .eq('ticker', ticker)
                .execute()
            )

            if result.data:

                existing = result.data[0]

                old_qty = float(
                    existing['quantity']
                )

                old_price = float(
                    existing['avg_price']
                )

                new_qty = old_qty + quantity

                if new_qty <= 0:

                    return False, "Quantidade inválida"

                new_avg_price = (

                    (old_qty * old_price)
                    + (quantity * price)

                ) / new_qty

                update_data = {

                    'quantity': new_qty,

                    'avg_price': new_avg_price,

                    'updated_at': datetime.now(
                        timezone.utc
                    ).isoformat()

                }

                # Merge asset metadata
                if metadata:

                    existing_meta = (
                        existing.get('metadata') or {}
                    )

                    if isinstance(existing_meta, str):

                        try:

                            existing_meta = json.loads(
                                existing_meta
                            )

                        except Exception:

                            existing_meta = {}

                    if not isinstance(existing_meta, dict):

                        existing_meta = {}

                    existing_meta.update(metadata)

                    update_data['metadata'] = existing_meta

                supabase.table('assets').update(
                    update_data
                ).eq(
                    'id', existing['id']
                ).eq(
                    'wallet_id', wallet_id
                ).execute()

                return True, (
                    f"{ticker} atualizado na carteira"
                )

            else:

                data = {

                    'wallet_id': wallet_id,

                    'ticker': ticker,

                    'quantity': quantity,

                    'avg_price': price,

                    'created_at': datetime.now(
                        timezone.utc
                    ).isoformat(),

                    'updated_at': datetime.now(
                        timezone.utc
                    ).isoformat()

                }

                if metadata:

                    data['metadata'] = metadata

                supabase.table('assets').insert(
                    data
                ).execute()

                return True, (
                    f"{ticker} adicionado à carteira"
                )

        except Exception as e:

            return False, (
                f"Erro ao adicionar ativo: {str(e)}"
            )


    @staticmethod
    def update_asset(
        user_id: int,
        ticker: str,
        quantity: float,
        price: float
    ) -> tuple[bool, str]:

        """Update asset in wallet."""

        try:

            supabase = get_supabase_client()

            result = supabase.table('assets').select(
                '*, wallets!inner(user_id)'
            ).eq(
                'wallets.user_id', user_id
            ).eq(
                'ticker', ticker
            ).execute()

            if not result.data:

                return False, "Ativo não encontrado"

            asset = result.data[0]

            supabase.table('assets').update({

                'quantity': quantity,

                'avg_price': price,

                'updated_at': datetime.now(
                    timezone.utc
                ).isoformat()

            }).eq(
                'id', asset['id']
            ).execute()

            return True, f"{ticker} atualizado"

        except Exception as e:

            return False, (
                f"Erro ao atualizar ativo: {str(e)}"
            )


    @staticmethod
    def remove_asset(
        user_id: int,
        ticker: str
    ) -> tuple[bool, str]:

        """Remove asset from wallet."""

        try:

            supabase = get_supabase_client()

            result = supabase.table('assets').select(
                '*, wallets!inner(user_id)'
            ).eq(
                'wallets.user_id', user_id
            ).eq(
                'ticker', ticker
            ).execute()

            if not result.data:

                return False, "Ativo não encontrado"

            asset = result.data[0]

            supabase.table('assets').delete().eq(
                'id', asset['id']
            ).execute()

            return True, (
                f"{ticker} removido da carteira"
            )

        except Exception as e:

            return False, (
                f"Erro ao remover ativo: {str(e)}"
            )
