"""Who is signed in.

Signing in: a magic link carries a one-time token. Trading it in creates an auth session,
and the browser keeps that session's token in an HttpOnly cookie. The database stores
only SHA-256 hashes of both tokens, so a copy of the database can't be used to sign in.
"""

import hashlib
import secrets
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuthSession, User

SESSION_COOKIE = "ohq_session"


def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def user_for_session_token(db: Session, token: str) -> User | None:
    return db.scalar(
        select(User)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(
            AuthSession.token_hash == hash_token(token),
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > func.now(),
        )
    )


def get_current_user(
    db: Annotated[Session, Depends(get_db)],
    ohq_session: Annotated[str | None, Cookie(include_in_schema=False)] = None,
) -> User:
    """The signed-in user, from the session cookie. Anyone else gets 401."""
    user = user_for_session_token(db, ohq_session) if ohq_session else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
    return user
