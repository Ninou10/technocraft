"""Password hashing, JWT access / refresh tokens, login rate limiting and role dependencies."""
import uuid
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import get_settings
from .db import get_db
from .models import AuditLog, LoginAttempt, User

ALGORITHM = "HS256"
REFRESH_COOKIE = "rt"
_bearer = HTTPBearer(auto_error=False)
_UNAUTHORIZED = HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})


def hash_password(password: str) -> str:
    """Return the bcrypt hash of a password (max 72 bytes, enforced by the schemas)."""
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=12)).decode()


def verify_password(password: str, hashed: str) -> bool:
    """Return True when the password matches the hash."""
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode())
    except ValueError:
        return False


def _encode(claims: dict, lifetime: timedelta) -> tuple[str, datetime]:
    now = datetime.now(timezone.utc)
    exp = now + lifetime
    token = jwt.encode({**claims, "iat": now, "nbf": now, "exp": exp}, get_settings().secret_key, ALGORITHM)
    return token, exp


def create_access_token(user: User) -> tuple[str, int]:
    """Return a short-lived access JWT and its lifetime in seconds."""
    minutes = get_settings().access_token_minutes
    token, _ = _encode({"sub": str(user.id), "role": user.role, "type": "access", "jti": uuid.uuid4().hex},
                       timedelta(minutes=minutes))
    return token, minutes * 60


def create_refresh_token(user: User, family_id: str) -> tuple[str, str, datetime]:
    """Return a refresh JWT, its jti and its expiry."""
    jti = uuid.uuid4().hex
    token, exp = _encode({"sub": str(user.id), "type": "refresh", "jti": jti, "fam": family_id},
                         timedelta(days=get_settings().refresh_token_days))
    return token, jti, exp


def decode_token(token: str, expected_type: str) -> dict:
    """Return the verified claims of a token of the expected type, or raise 401."""
    try:
        claims = jwt.decode(token, get_settings().secret_key, algorithms=[ALGORITHM],
                            options={"require": ["exp", "iat", "sub", "type", "jti"]})
    except jwt.PyJWTError:
        raise _UNAUTHORIZED
    if claims.get("type") != expected_type:
        raise _UNAUTHORIZED
    return claims


def client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


def audit(db: Session, action: str, user_id: int | None = None, detail: str = "", ip: str = "") -> None:
    """Append an audit-log entry (committed by the caller)."""
    db.add(AuditLog(user_id=user_id, action=action, detail=detail[:500], ip=ip))


def too_many_failures(db: Session, username: str) -> bool:
    """Return True when the username has reached the failed-login limit in the current window."""
    s = get_settings()
    since = datetime.now(timezone.utc) - timedelta(minutes=s.login_window_minutes)
    n = db.scalar(select(func.count()).select_from(LoginAttempt).where(
        LoginAttempt.username == username, LoginAttempt.success.is_(False), LoginAttempt.at >= since))
    return (n or 0) >= s.login_max_failures


def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
                     db: Session = Depends(get_db)) -> User:
    """Return the active user of a valid access token, or raise 401."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise _UNAUTHORIZED
    claims = decode_token(credentials.credentials, "access")
    user = db.get(User, int(claims["sub"]))
    if user is None or not user.is_active:
        raise _UNAUTHORIZED
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Return the user when it has the admin role, or raise 403."""
    if user.role != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin role required")
    return user
