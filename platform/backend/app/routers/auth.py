"""Login, refresh-token rotation (with reuse detection), logout and current user."""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..config import get_settings
from ..db import get_db
from ..models import LoginAttempt, RefreshToken, User
from ..schemas import LoginIn, TokenOut, UserOut
from ..security import (REFRESH_COOKIE, audit, client_ip, create_access_token, create_refresh_token, decode_token,
                        get_current_user, hash_password, too_many_failures, verify_password)

router = APIRouter(prefix="/api/auth", tags=["auth"])
_DUMMY_HASH = hash_password(uuid.uuid4().hex)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _set_cookie(response: Response, token: str, expires: datetime) -> None:
    response.set_cookie(REFRESH_COOKIE, token, httponly=True, secure=get_settings().cookie_secure, samesite="strict",
                        path="/api/auth", max_age=int((expires - datetime.now(timezone.utc)).total_seconds()))


def _reject(detail: str) -> JSONResponse:
    r = JSONResponse({"detail": detail}, status_code=status.HTTP_401_UNAUTHORIZED)
    r.delete_cookie(REFRESH_COOKIE, path="/api/auth")
    return r


def _require_xhr(request: Request) -> None:
    if request.headers.get("x-requested-with") != "XMLHttpRequest":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Missing X-Requested-With header")


def _issue(db: Session, user: User, family_id: str, response: Response) -> tuple[TokenOut, str]:
    access, ttl = create_access_token(user)
    refresh, jti, exp = create_refresh_token(user, family_id)
    db.add(RefreshToken(jti=jti, family_id=family_id, user_id=user.id, expires_at=exp))
    _set_cookie(response, refresh, exp)
    return TokenOut(access_token=access, expires_in=ttl, user=UserOut.model_validate(user)), jti


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, response: Response, db: Session = Depends(get_db)):
    """Check credentials (rate limited); return an access token and set the refresh cookie."""
    ip = client_ip(request)
    if too_many_failures(db, body.username):
        audit(db, "login_blocked", detail=body.username, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed attempts. Try again later.")
    user = db.scalar(select(User).where(User.username == body.username))
    ok = verify_password(body.password, user.hashed_password if user else _DUMMY_HASH) and bool(user and user.is_active)
    db.add(LoginAttempt(username=body.username, ip=ip, success=ok))
    if not ok:
        audit(db, "login_failed", detail=body.username, ip=ip)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")
    out, _ = _issue(db, user, uuid.uuid4().hex, response)
    audit(db, "login", user.id, ip=ip)
    db.commit()
    return out


@router.post("/refresh", response_model=TokenOut)
def refresh(request: Request, response: Response, db: Session = Depends(get_db)):
    """Rotate the refresh token; a reused (already rotated) token revokes its whole family."""
    _require_xhr(request)
    token = request.cookies.get(REFRESH_COOKIE)
    if not token:
        return _reject("Not authenticated")
    try:
        claims = decode_token(token, "refresh")
    except HTTPException:
        return _reject("Not authenticated")
    row = db.scalar(select(RefreshToken).where(RefreshToken.jti == claims["jti"]))
    now = datetime.now(timezone.utc)
    if row is None:
        return _reject("Not authenticated")
    if row.revoked_at is not None:
        db.execute(update(RefreshToken).where(RefreshToken.family_id == row.family_id,
                                              RefreshToken.revoked_at.is_(None)).values(revoked_at=now))
        audit(db, "refresh_reuse_detected", row.user_id, ip=client_ip(request))
        db.commit()
        return _reject("Session revoked")
    user = db.get(User, row.user_id)
    if _aware(row.expires_at) <= now or user is None or not user.is_active:
        return _reject("Not authenticated")
    out, new_jti = _issue(db, user, row.family_id, response)
    row.revoked_at, row.replaced_by = now, new_jti
    db.commit()
    return out


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: Request, db: Session = Depends(get_db)):
    """Revoke the session family of the refresh cookie and clear the cookie."""
    _require_xhr(request)
    token = request.cookies.get(REFRESH_COOKIE)
    if token:
        try:
            claims = decode_token(token, "refresh")
            db.execute(update(RefreshToken).where(RefreshToken.family_id == claims.get("fam"),
                                                  RefreshToken.revoked_at.is_(None))
                       .values(revoked_at=datetime.now(timezone.utc)))
            audit(db, "logout", int(claims["sub"]), ip=client_ip(request))
            db.commit()
        except HTTPException:
            pass
    r = Response(status_code=status.HTTP_204_NO_CONTENT)
    r.delete_cookie(REFRESH_COOKIE, path="/api/auth")
    return r


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    """Return the authenticated user."""
    return user
