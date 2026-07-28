"""
Auth Routes
===========
Location: app/api/auth_routes.py

Endpoints:
  POST /auth/login              -> JWT token (open)
  GET  /auth/me                 -> current user profile (any authenticated user)
  POST /auth/users              -> create user (admin only)
  GET  /auth/users              -> list all users (admin only)
  PATCH /auth/users/{id}/role   -> change a user's role (admin only)
  PATCH /auth/users/{id}/deactivate -> deactivate a user (admin only)
"""
import uuid
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from app.api.deps   import get_current_user, require_role
from app.core.auth  import (
    hash_password, verify_password, create_access_token,
    ALL_ROLES, ROLE_ADMIN,
)

router = APIRouter()


# ── Request / response models ──────────────────────────────────────────────────

class LoginRequest(BaseModel):
    username: str
    password: str


class UserCreate(BaseModel):
    username: str
    password: str
    email:    str = ""
    role:     str = "viewer"


class RoleUpdate(BaseModel):
    role: str


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/login", tags=["Auth"])
async def login(body: LoginRequest):
    """
    Exchange username + password for a JWT Bearer token.

    The token encodes the user's id, username, and role.
    Default expiry: 8 hours (configurable via JWT_EXPIRE_MINUTES in .env).
    """
    from app.core.database import db
    user = db.get_user_by_username(body.username)

    if not user or not verify_password(body.password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect username or password.",
        )
    if not user["is_active"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated.",
        )

    token = create_access_token({
        "sub":      user["id"],
        "username": user["username"],
        "role":     user["role"],
    })
    return {
        "access_token": token,
        "token_type":   "bearer",
        "username":     user["username"],
        "role":         user["role"],
    }


@router.get("/me", tags=["Auth"])
async def me(current_user: dict = Depends(get_current_user)):
    """Return the authenticated caller's profile (never exposes hashed_password)."""
    safe = {k: v for k, v in current_user.items() if k != "hashed_password"}
    return safe


@router.post("/users", tags=["Auth"], status_code=status.HTTP_201_CREATED)
async def create_user(
    body:  UserCreate,
    admin: dict = Depends(require_role(ROLE_ADMIN)),
):
    """Create a new user. Admin role required."""
    from app.core.database import db

    if body.role not in ALL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid role '{body.role}'. Choose from: {ALL_ROLES}",
        )
    if db.get_user_by_username(body.username):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Username '{body.username}' is already taken.",
        )

    user_id = str(uuid.uuid4())
    db.create_user(user_id, body.username, body.email, hash_password(body.password), body.role)

    return {
        "user_id":  user_id,
        "username": body.username,
        "role":     body.role,
        "message":  "User created successfully.",
    }


@router.get("/users", tags=["Auth"])
async def list_users(admin: dict = Depends(require_role(ROLE_ADMIN))):
    """List all users. Admin role required."""
    from app.core.database import db
    return {"users": db.list_users()}


@router.patch("/users/{user_id}/role", tags=["Auth"])
async def change_role(
    user_id: str,
    body:    RoleUpdate,
    admin:   dict = Depends(require_role(ROLE_ADMIN)),
):
    """Change a user's role. Admin role required."""
    from app.core.database import db

    if body.role not in ALL_ROLES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid role. Choose from: {ALL_ROLES}",
        )
    if not db.get_user_by_id(user_id):
        raise HTTPException(status_code=404, detail=f"User '{user_id}' not found.")

    db.update_user_role(user_id, body.role)
    return {"user_id": user_id, "role": body.role}


@router.patch("/users/{user_id}/deactivate", tags=["Auth"])
async def deactivate_user(
    user_id: str,
    admin:   dict = Depends(require_role(ROLE_ADMIN)),
):
    """Deactivate a user account. Admin role required."""
    from app.core.database import db

    user = db.get_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=404, detail=f"User '{user_id}' not found.")
    if user["id"] == admin["id"]:
        raise HTTPException(status_code=400, detail="You cannot deactivate your own account.")

    db.deactivate_user(user_id)
    return {"user_id": user_id, "is_active": False}
