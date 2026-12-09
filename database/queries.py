
"""
Async Database Queries for Supabase
"""
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from .connection import get_supabase_client, get_supabase_admin_client
from .models import User, UserCreate, Wallet, WalletCreate, Asset, AssetCreate, AssetUpdate
import bcrypt
import logging

logger = logging.getLogger(__name__)


class UserQueries:
    """User-related database operations"""

    @staticmethod
    def create_user(user_data: UserCreate) -> tuple[bool, str]:
        """
        Create a new user

        Args:
            user_data: UserCreate model with username, email, password

        Returns:
            tuple: (success: bool, message: str)
        """
        try:
            supabase = get_supabase_admin_client()

            # Check if username already exists
            existing_username = supabase.table('users').select('id').eq('username', user_data.username).execute()
            if existing_username.data:
                return False, "Nome de usuário já está em uso"

            # Check if email already exists
            existing_email = supabase.table('users').select('id').eq('email', user_data.email).execute()
            if existing_email.data:
                return False, "Email já está cadastrado"

            if len(user_data.password.encode("utf-8")) > 72:
                return False, "A senha deve ter no máximo 72 bytes"

            # Hash password
            hashed_password = bcrypt.hashpw(
                user_data.password.encode('utf-8'),
                bcrypt.gensalt()
            ).decode('utf-8')

            # Insert user (default plan: Free)
            result = supabase.table('users').insert({
                'username': user_data.username,
                'email': user_data.email,
                'password_hash': hashed_password,
                'plan_name': 'Free',
                'created_at': datetime.utcnow().isoformat()
            }).execute()

            return True, "Usuário criado com sucesso"

        except Exception as e:
            error_msg = str(e)

            # Parse Supabase errors
            if 'duplicate key' in error_msg.lower():
                if 'users_email_key' in error_msg:
                    return False, "Email já está cadastrado"
                elif 'users_username_key' in error_msg:
                    return False, "Nome de usuário já está em uso"
                else:
                    return False, "Usuário ou email já existe"

            logger.error("Falha no cadastro de usuário", exc_info=False)
            return False, "Não foi possível criar o usuário. Tente novamente."

    @staticmethod
    def verify_user(username_or_email: str, password: str) -> Optional[Dict[str, Any]]:
        """
        Verify user credentials (accepts username OR email)

        Args:
            username_or_email: Username or email
            password: Plain text password

        Returns:
            User dict if valid, None otherwise
        """
        try:
            supabase = get_supabase_admin_client()

            # Exact filters: never interpolate user input into PostgREST expressions.
            result = supabase.table('users').select('*').eq(
                'username', username_or_email
            ).execute()

            if not result.data:
                result = supabase.table('users').select('*').eq(
                    'email', username_or_email
                ).execute()

            if len(result.data or []) != 1:
                return None

            user = result.data[0]

            # Check if user has password_hash (local auth)
            if not user.get('password_hash'):
                return None

            # Verify password
            if bcrypt.checkpw(
                password.encode('utf-8'),
                user['password_hash'].encode('utf-8')
            ):
                return {
                    k: v for k, v in user.items()
                    if k != 'password_hash'
                }

            return None

        except Exception as e:
            logger.error("Falha na verificação de credenciais")
            return None

    @staticmethod
    def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
        """Get user by ID"""
        try:
            if user_id is None:
                return None

            supabase = get_supabase_admin_client()

            result = supabase.table('users').select('*').eq(
                'id', user_id
            ).execute()

            if result.data:
                user = result.data[0]

                if not user.get('plan_name'):
                    user['plan_name'] = 'Free'

                return {
                    k: v for k, v in user.items()
                    if k != 'password_hash'
                }

            return None

        except Exception as e:
            logger.error("Falha na consulta de usuário")
            return None

    @staticmethod
    def update_user_plan(user_id, plan_name: str) -> bool:
        """Update user's subscription plan"""
        try:
            supabase = get_supabase_client()

            if not supabase:
                logger.error("[update_user_plan] No Supabase client available")
                return False

            logger.info(
                f"[update_user_plan] Attempting: "
                f"user_id={user_id} "
                f"(type={type(user_id).__name__}) "
                f"-> plan '{plan_name}'"
            )

            # First verify the user exists and check current columns
            verify = supabase.table('users').select('*').eq(
                'id', user_id
            ).execute()

            if not verify.data:
                logger.error(
                    f"[update_user_plan] User {user_id} NOT FOUND in Supabase"
                )
                return False

            current_user = verify.data[0]
            current_cols = list(current_user.keys())

            logger.info(
                f"[update_user_plan] User {user_id} found. "
                f"Current plan='{current_user.get('plan_name', 'N/A')}'. "
                f"Columns: {current_cols}"
            )

            # Check if plan_name column exists
            if 'plan_name' not in current_cols:
                logger.error(
                    "[update_user_plan] COLUMN 'plan_name' "
                    "DOES NOT EXIST in users table!"
                )
                return False

            # Try standard update
            try:
                result = supabase.table('users').update({
                    'plan_name': plan_name
                }).eq('id', user_id).execute()

                updated = result.data if result.data else []

                if updated:
                    logger.info(
                        f"[update_user_plan] SUCCESS: "
                        f"user {user_id} -> plan '{plan_name}'"
                    )
                    return True

                logger.warning(
                    "[update_user_plan] Update returned 0 rows (RLS?)."
                )

            except Exception as update_err:
                logger.error(
                    "[update_user_plan] UPDATE threw exception"
                )

                # Try direct SQL via RPC as last resort
                try:
                    logger.info(
                        "[update_user_plan] Trying direct SQL via rpc..."
                    )

                    rpc_result = supabase.rpc('update_user_plan', {
                        'p_user_id': user_id,
                        'p_plan_name': plan_name
                    }).execute()

                    if rpc_result.data:
                        logger.info(
                            f"[update_user_plan] SUCCESS via RPC: "
                            f"user {user_id} -> plan '{plan_name}'"
                        )
                        return True

                except Exception as rpc_err:
                    logger.warning(
                        "[update_user_plan] RPC not available"
                    )

            return False

        except Exception as e:
            logger.error(
                f"[update_user_plan] EXCEPTION for user {user_id}"
            )
            return False

    @staticmethod
    def login_google_user(email: str, google_id: str) -> Optional[Dict[str, Any]]:
        """
        Login or create user via Google OAuth

        Args:
            email: Google email
            google_id: Google user ID

        Returns:
            User dict
        """
        try:
            supabase = get_supabase_client()

            # Check if user exists
            result = supabase.table('users').select('*').eq(
                'google_id', google_id
            ).execute()

            if result.data:
                return result.data[0]

            # Create new user (default plan: Free)
            username = email.split('@')[0]

            result = supabase.table('users').insert({
                'username': username,
                'email': email,
                'google_id': google_id,
                'plan_name': 'Free',
                'created_at': datetime.utcnow().isoformat()
            }).execute()

            return result.data[0] if result.data else None

        except Exception as e:
            logger.error("Error with Google login")
            return None


class WalletQueries:
    """Wallet-related database operations"""

    @staticmethod
    def get_wallets(user_id: int) -> List[Dict[str, Any]]:
        """Get all wallets for a user"""
        try:
            supabase = get_supabase_client()

            result = supabase.table('wallets').select('*').eq(
                'user_id', user_id
            ).execute()

            return result.data if result.data else []

        except Exception as e:
            print(f"Error getting wallets: {e}")
            return []

    @staticmethod
    def create_wallet(user_id: int, name: str) -> tuple[bool, str]:
        """Create a new wallet"""
        try:
            supabase = get_supabase_client()

            result = supabase.table('wallets').insert({
                'user_id': user_id,
                'name': name,
                'created_at': datetime.utcnow().isoformat()
            }).execute()

            return True, "Carteira criada com sucesso"

        except Exception as e:
            return False, f"Erro ao criar carteira: {str(e)}"

    @staticmethod
    def delete_wallet(user_id: int, wallet_id: int) -> tuple[bool, str]:
        """Delete a wallet and all its assets"""
        try:
            supabase = get_supabase_client()

            # Verify wallet belongs to user
            wallet = supabase.table('wallets').select('id').eq(
                'id', wallet_id
            ).eq('user_id', user_id).execute()

            if not wallet.data:
                return False, "Carteira nao encontrada"

            # Delete all assets in this wallet first
            supabase.table('assets').delete().eq(
                'wallet_id', wallet_id
            ).execute()

            # Delete the wallet itself
            supabase.table('wallets').delete().eq(
                'id', wallet_id
            ).eq('user_id', user_id).execute()

            return True, "Carteira excluida com sucesso"

        except Exception as e:
            return False, f"Erro ao excluir carteira: {str(e)}"


class AssetQueries:
    """Asset-related database operations"""

    @staticmethod
    def get_portfolio(
        user_id: int,
        wallet_id: Optional[int] = None
    ) -> List[Dict[str, Any]]:
        """
        Get user's portfolio

        Args:
            user_id: User ID
            wallet_id: Optional wallet ID to filter

        Returns:
            List of assets with wallet info
        """
        try:
            supabase = get_supabase_client()

            query = supabase.table('assets').select(
                '*, wallets!inner(user_id, name)'
            ).eq('wallets.user_id', user_id)

            if wallet_id:
                query = query.eq('wallet_id', wallet_id)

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
        """Add or update asset in wallet"""
        try:
            supabase = get_supabase_client()

            # Check if asset already exists
            result = supabase.table('assets').select('*').eq(
                'wallet_id', wallet_id
            ).eq('ticker', ticker).execute()

            if result.data:
                # Update existing asset (average price calculation)
                existing = result.data[0]

                old_qty = float(existing['quantity'])
                old_price = float(existing['avg_price'])

                new_qty = old_qty + quantity

                new_avg_price = (
                    (old_qty * old_price) + (quantity * price)
                ) / new_qty

                update_data = {
                    'quantity': new_qty,
                    'avg_price': new_avg_price,
                    'updated_at': datetime.utcnow().isoformat()
                }

                # Merge metadata if provided
                if metadata:
                    existing_meta = existing.get('metadata') or {}

                    if isinstance(existing_meta, str):
                        import json

                        try:
                            existing_meta = json.loads(existing_meta)
                        except:
                            existing_meta = {}

                    # Merge new metadata on top of existing
                    existing_meta.update(metadata)
                    update_data['metadata'] = existing_meta

                supabase.table('assets').update(
                    update_data
                ).eq('id', existing['id']).execute()

                return True, f"{ticker} atualizado na carteira"

            else:
                # Insert new asset
                data = {
                    'wallet_id': wallet_id,
                    'ticker': ticker.upper(),
                    'quantity': quantity,
                    'avg_price': price,
                    'created_at': datetime.utcnow().isoformat(),
                    'updated_at': datetime.utcnow().isoformat()
                }

                if metadata:
                    data['metadata'] = metadata

                supabase.table('assets').insert(data).execute()

                return True, f"{ticker} adicionado à carteira"

        except Exception as e:
            return False, f"Erro ao adicionar ativo: {str(e)}"

    @staticmethod
    def update_asset(
        user_id: int,
        ticker: str,
        quantity: float,
        price: float
    ) -> tuple[bool, str]:
        """Update asset in wallet"""
        try:
            supabase = get_supabase_client()

            # Find asset
            result = supabase.table('assets').select(
                '*, wallets!inner(user_id)'
            ).eq('wallets.user_id', user_id).eq(
                'ticker', ticker
            ).execute()

            if not result.data:
                return False, "Ativo não encontrado"

            asset = result.data[0]

            supabase.table('assets').update({
                'quantity': quantity,
                'avg_price': price,
                'updated_at': datetime.utcnow().isoformat()
            }).eq('id', asset['id']).execute()

            return True, f"{ticker} atualizado"

        except Exception as e:
            return False, f"Erro ao atualizar ativo: {str(e)}"

    @staticmethod
    def remove_asset(
        user_id: int,
        ticker: str
    ) -> tuple[bool, str]:
        """Remove asset from wallet"""
        try:
            supabase = get_supabase_client()

            # Find and delete asset
            result = supabase.table('assets').select(
                '*, wallets!inner(user_id)'
            ).eq('wallets.user_id', user_id).eq(
                'ticker', ticker
            ).execute()

            if not result.data:
                return False, "Ativo não encontrado"

            asset = result.data[0]

            supabase.table('assets').delete().eq(
                'id', asset['id']
            ).execute()

            return True, f"{ticker} removido da carteira"

        except Exception as e:
            return False, f"Erro ao remover ativo: {str(e)}"
