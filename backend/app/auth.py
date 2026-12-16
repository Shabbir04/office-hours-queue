"""Who is signed in."""

from fastapi import HTTPException, status

from app.models import User


def get_current_user() -> User:
    """The signed-in user.

    Sign-in arrives in week 5 (a magic link, then a session cookie). Until then nobody
    can be signed in, so every endpoint that needs a user answers 401. Tests swap this
    function out to act as a chosen user; the app itself has no way around it.
    """
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to continue.")
