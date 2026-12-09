
"""
SCOPE3 - Supabase Database Connection Module
Provides separate public and privileged backend clients.
"""

import os
from typing import Optional
from supabase import create_client, Client
from dotenv import load_dotenv

load_dotenv()

# Supabase credentials
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY")

# Independent client instances
_supabase_client: Optional[Client] = None
_supabase_admin_client: Optional[Client] = None


def get_supabase_client() -> Optional[Client]:
    """
    Get or create the standard Supabase client.
    Public access remains subject to RLS policies.
    """
    global _supabase_client

    if _supabase_client is None:
        if not SUPABASE_URL or not SUPABASE_KEY:
            return None

        _supabase_client = create_client(
            SUPABASE_URL,
            SUPABASE_KEY
        )

    return _supabase_client


def get_supabase_admin_client() -> Client:
    """
    Get or create a privileged backend client.

    SECURITY:
    - Server-side use only.
    - Never expose the secret key to the frontend.
    - This client bypasses RLS.
    - Only use in explicitly authorized operations.
    - Never use for user authentication sessions.
    """
    global _supabase_admin_client

    if _supabase_admin_client is None:
        if not SUPABASE_URL or not SUPABASE_SECRET_KEY:
            raise RuntimeError(
                "Supabase backend credentials are not configured."
            )

        if not SUPABASE_SECRET_KEY.startswith("sb_secret_"):
            raise RuntimeError(
                "Invalid Supabase backend key type."
            )

        _supabase_admin_client = create_client(
            SUPABASE_URL,
            SUPABASE_SECRET_KEY
        )

    return _supabase_admin_client


# Preserve compatibility with existing modules
supabase = get_supabase_client
