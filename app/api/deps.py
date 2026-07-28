"""
API Dependencies
================
Location: app/api/deps.py

Authentication priority (highest to lowest):
  1. Valid JWT token  ->  decoded user dict from DB
  2. Legacy BMS_API_KEY Bearer token  ->  synthetic admin user
  3. No auth configured (BMS_API_KEY="" AND no users)  ->  anonymous open-access

Role-based dependency factory:
  require_role(min_role) returns a FastAPI Depends that enforces a minimum privilege level.
"""
import os
from fastapi import HTTPException, Security, Depends, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.core.auth import decode_access_token, role_meets_requirement, ROLE_ADMIN

_bearer = HTTPBearer(auto_error=False)

_ANON_USER    = {"id": "anon",    "username": "anonymous", "role": ROLE_ADMIN, "is_active": 1}
_API_KEY_USER = {"id": "api_key", "username": "api_key",   "role": ROLE_ADMIN, "is_active": 1}


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Security(_bearer),
) -> dict:
    """
    Resolve the caller's identity.

    Returns a user dict with at minimum: {id, username, role, is_active}.
    Raises HTTP 401/403 on auth failure.
    """
    api_key = os.getenv("BMS_API_KEY", "")
    token   = credentials.credentials if credentials else None

    # Try JWT first
    if token:
        try:
            claims  = decode_access_token(token)
            user_id = claims.get("sub")
            if user_id:
                from app.core.database import db
                user = db.get_user_by_id(user_id)
                if user and user["is_active"]:
                    return dict(user)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="User not found or account disabled.",
                    headers={"WWW-Authenticate": "Bearer"},
                )
        except ValueError:
            pass  # not a valid JWT; fall through to legacy key check

        # Legacy BMS_API_KEY check
        if api_key and token == api_key:
            return _API_KEY_USER

        # Token present but neither valid JWT nor matching legacy key
        if api_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token.",
                headers={"WWW-Authenticate": "Bearer"},
            )

    # No token presented
    if api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Open-access mode (BMS_API_KEY="" -- local dev only)
    return _ANON_USER


def verify_api_key(
    credentials: HTTPAuthorizationCredentials = Security(_bearer),
) -> str:
    """
    Legacy compatibility shim used by existing route decorators.

    Delegates to get_current_user() and returns the username string so that
    existing `_: str = Depends(verify_api_key)` signatures continue to work.
    """
    user = get_current_user(credentials)
    return user["username"]


def require_role(min_role: str):
    """
    Dependency factory that enforces a minimum role.

    Usage:
        @router.post("/run-pipeline")
        async def run(user: dict = Depends(require_role(ROLE_ANALYST))):
            ...
    """
    def _check(user: dict = Depends(get_current_user)) -> dict:
        if not role_meets_requirement(user.get("role", ""), min_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This action requires at least the '{min_role}' role.",
            )
        return user
    return _check
