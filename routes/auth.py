
"""
SCOPE3 - Authentication Routes
Login, Register, Logout, Google OAuth
"""

import os
import logging
import secrets
import hmac
import httpx

from urllib.parse import urlencode
from datetime import timedelta

from fastapi import APIRouter, Request, Form, HTTPException, Depends, Response
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask
from modules.market_login_refresh import refresh_after_login

from database.queries import UserQueries
from database.models import UserCreate, UserLogin
from utils.security import create_access_token, decode_access_token, sanitize_input


router = APIRouter()
templates = Jinja2Templates(directory="templates")
logger = logging.getLogger(__name__)

# Token expiration
ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24

# Google OAuth configuration
GOOGLE_REDIRECT_URI = os.getenv(
    "GOOGLE_REDIRECT_URI",
    "https://scope3.com.br/auth/google/callback"
)

OAUTH_STATE_COOKIE = "__Host-scope3_oauth_state"
OAUTH_STATE_EXPIRE_SECONDS = 600


# ============================================
# AUTHENTICATION HELPERS
# ============================================

def render_template(request, name, context=None):
    """Render templates using current Starlette syntax."""
    return templates.TemplateResponse(
        request=request,
        name=name,
        context=context or {}
    )


def create_login_response(user):
    """Create authenticated session and redirect."""

    access_token = create_access_token(
        data={
            "user_id": user["id"],
            "username": user["username"]
        },
        expires_delta=timedelta(
            minutes=ACCESS_TOKEN_EXPIRE_MINUTES
        )
    )

    response = RedirectResponse(
        url="/dashboard",
        status_code=303,
        background=BackgroundTask(refresh_after_login)
    )

    response.set_cookie(
        key="access_token",
        value=f"Bearer {access_token}",
        httponly=True,
        secure=True,
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        samesite="lax",
        path="/"
    )

    return response


def clear_oauth_state(response):
    """Remove temporary OAuth state cookie."""

    response.delete_cookie(
        key=OAUTH_STATE_COOKIE,
        path="/",
        secure=True,
        httponly=True,
        samesite="lax"
    )

    return response


def google_error(error_code):
    """Return sanitized Google authentication error."""

    response = RedirectResponse(
        url="/auth/login?" + urlencode({
            "error": error_code
        }),
        status_code=303
    )

    return clear_oauth_state(response)


# ============================================
# LOGIN
# ============================================

@router.get("/login", response_class=HTMLResponse)
async def login_page(
    request: Request,
    error: str = None
):
    """Render login page."""

    return render_template(
        request,
        "auth/login.html",
        {"error": error}
    )


@router.post("/login")
async def login(
    request: Request,
    response: Response,
    username: str = Form(...),
    password: str = Form(...)
):
    """Process login form."""

    username = sanitize_input(
        username,
        max_length=100
    )

    user = UserQueries.verify_user(
        username,
        password
    )

    if not user:
        return render_template(
            request,
            "auth/login.html",
            {
                "error": (
                    "Credenciais inválidas. "
                    "Verifique seu usuário e senha."
                ),
                "username": username
            }
        )

    return create_login_response(user)


# ============================================
# REGISTER
# ============================================

@router.get("/register", response_class=HTMLResponse)
async def register_page(
    request: Request,
    error: str = None
):
    """Render registration page."""

    return render_template(
        request,
        "auth/register.html",
        {"error": error}
    )


@router.post("/register")
async def register(
    request: Request,
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: str = Form(...)
):
    """Process registration form."""

    username = sanitize_input(
        username,
        max_length=50
    )

    email = sanitize_input(
        email,
        max_length=100
    )

    if password != password_confirm:
        return render_template(
            request,
            "auth/register.html",
            {
                "error": "As senhas não coincidem",
                "username": username,
                "email": email
            }
        )

    if len(password.encode("utf-8")) > 72:
        return render_template(
            request,
            "auth/register.html",
            {
                "error": "A senha excede o tamanho permitido.",
                "username": username,
                "email": email
            }
        )

    try:
        user_data = UserCreate(
            username=username,
            email=email,
            password=password
        )

    except ValueError:
        return render_template(
            request,
            "auth/register.html",
            {
                "error": "Verifique os dados informados.",
                "username": username,
                "email": email
            }
        )

    success, message = UserQueries.create_user(
        user_data
    )

    if not success:
        return render_template(
            request,
            "auth/register.html",
            {
                "error": message,
                "username": username,
                "email": email
            }
        )

    return RedirectResponse(
        url="/auth/login?registered=true",
        status_code=303
    )


# ============================================
# LOGOUT
# ============================================

@router.post("/logout")
async def logout(response: Response):
    """Logout user by clearing cookies."""

    response = RedirectResponse(
        url="/auth/login",
        status_code=303
    )

    response.delete_cookie(
        key="access_token",
        path="/",
        secure=True,
        httponly=True,
        samesite="lax"
    )

    return clear_oauth_state(response)


# ============================================
# CURRENT USER
# ============================================

@router.get("/me")
async def get_current_user(request: Request):
    """Get current authenticated user."""

    user = await get_current_user_from_cookie(
        request
    )

    return {
        "id": user["id"],
        "username": user["username"],
        "email": user["email"]
    }


async def get_current_user_from_cookie(
    request: Request
):
    """Dependency for protected routes."""

    token = request.cookies.get(
        "access_token"
    )

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Not authenticated"
        )

    if token.startswith("Bearer "):
        token = token[7:]

    payload = decode_access_token(token)

    if not payload or payload.get("user_id") is None:
        raise HTTPException(
            status_code=401,
            detail="Invalid token"
        )

    user = UserQueries.get_user_by_id(
        payload.get("user_id")
    )

    if not user:
        raise HTTPException(
            status_code=404,
            detail="User not found"
        )

    return user


async def get_optional_user(request: Request):
    """Return current user or None."""

    try:
        return await get_current_user_from_cookie(
            request
        )

    except HTTPException:
        return None

    except Exception:
        logger.warning(
            "Optional authentication failed"
        )
        return None


# ============================================
# FORGOT PASSWORD
# ============================================

@router.get(
    "/forgot-password",
    response_class=HTMLResponse
)
async def forgot_password_page(
    request: Request
):
    """Render forgot password page."""

    return render_template(
        request,
        "auth/forgot_password.html"
    )


@router.post("/forgot-password")
async def forgot_password(
    request: Request,
    email: str = Form(...)
):
    """
    Password recovery placeholder.
    Email delivery is not implemented yet.
    """

    email = sanitize_input(
        email,
        max_length=100
    )

    return render_template(
        request,
        "auth/forgot_password.html",
        {
            "success": (
                "A recuperação automática de senha "
                "estará disponível em breve."
            )
        }
    )


# ============================================
# GOOGLE OAUTH - LOGIN
# ============================================

@router.get("/google/login")
async def google_login(request: Request):
    """Initiate protected Google OAuth flow."""

    client_id = os.getenv("GOOGLE_CLIENT_ID")
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET")

    if not client_id or not client_secret:
        return render_template(
            request,
            "auth/login.html",
            {
                "error": (
                    "Login com Google não está configurado."
                )
            }
        )

    # Use the configured production callback host.
    if request.url.hostname != "scope3.com.br":
        return RedirectResponse(
            url="https://scope3.com.br/auth/google/login",
            status_code=303
        )

    # Cryptographically secure anti-CSRF state.
    state = secrets.token_urlsafe(32)

    params = {
        "client_id": client_id,
        "redirect_uri": GOOGLE_REDIRECT_URI,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "access_type": "online",
        "prompt": "select_account"
    }

    google_auth_url = (
        "https://accounts.google.com/o/oauth2/v2/auth?"
        + urlencode(params)
    )

    response = RedirectResponse(
        url=google_auth_url,
        status_code=303
    )

    response.set_cookie(
        key=OAUTH_STATE_COOKIE,
        value=state,
        max_age=OAUTH_STATE_EXPIRE_SECONDS,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/"
    )

    return response


# ============================================
# GOOGLE OAUTH - CALLBACK
# ============================================

@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str = None,
    error: str = None,
    state: str = None
):
    """Validate Google OAuth callback."""

    # Validate OAuth state before processing.
    expected_state = request.cookies.get(
        OAUTH_STATE_COOKIE
    )

    if (
        not state
        or not expected_state
        or not hmac.compare_digest(
            state.encode("utf-8"),
            expected_state.encode("utf-8")
        )
    ):
        logger.warning(
            "Google OAuth state validation failed"
        )

        return google_error(
            "google_invalid_state"
        )

    if error or not code:
        return google_error(
            "google_auth_failed"
        )

    client_id = os.getenv(
        "GOOGLE_CLIENT_ID"
    )

    client_secret = os.getenv(
        "GOOGLE_CLIENT_SECRET"
    )

    if not client_id or not client_secret:
        return google_error(
            "google_not_configured"
        )

    try:
        async with httpx.AsyncClient(
            timeout=20.0
        ) as client:

            # Exchange authorization code for token.
            token_response = await client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                    "redirect_uri": GOOGLE_REDIRECT_URI
                }
            )

            if token_response.status_code != 200:

                logger.warning(
                    "Google token exchange failed: HTTP %s",
                    token_response.status_code
                )

                return google_error(
                    "google_token_failed"
                )

            tokens = token_response.json()

            google_access_token = tokens.get(
                "access_token"
            )

            if not google_access_token:
                return google_error(
                    "google_token_failed"
                )

            # Obtain authenticated Google identity.
            user_info_response = await client.get(
                "https://openidconnect.googleapis.com/v1/userinfo",
                headers={
                    "Authorization": (
                        f"Bearer {google_access_token}"
                    )
                }
            )

            if user_info_response.status_code != 200:

                logger.warning(
                    "Google userinfo failed: HTTP %s",
                    user_info_response.status_code
                )

                return google_error(
                    "google_userinfo_failed"
                )

            user_info = user_info_response.json()

        # Extract verified identity.
        email = user_info.get("email")
        google_id = user_info.get("sub")
        email_verified = user_info.get(
            "email_verified"
        )

        if not isinstance(email, str) or not email:
            return google_error(
                "google_no_email"
            )

        if not isinstance(google_id, str) or not google_id:
            return google_error(
                "google_invalid_identity"
            )

        if email_verified is not True:

            logger.warning(
                "Google OAuth email is not verified"
            )

            return google_error(
                "google_email_not_verified"
            )

        # Authenticate using verified Google identity.
        user = UserQueries.login_google_user(
            email=email,
            google_id=google_id
        )

        if not user:

            logger.warning(
                "Google identity validated, "
                "but local user authentication failed"
            )

            return google_error(
                "google_login_failed"
            )

        response = create_login_response(user)

        return clear_oauth_state(response)

    except httpx.TimeoutException:

        logger.warning(
            "Google OAuth request timeout"
        )

        return google_error(
            "google_timeout"
        )

    except Exception as exc:

        logger.error(
            "Google OAuth error: %s",
            type(exc).__name__
        )

        return google_error(
            "google_auth_error"
        )
