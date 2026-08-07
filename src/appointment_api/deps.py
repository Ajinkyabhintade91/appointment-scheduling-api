"""Shared FastAPI dependencies."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .config import settings
from .db import get_db
from .models import Role, User
from .security import decode_access_token

bearer_scheme = HTTPBearer(auto_error=False)

DbSession = Annotated[Session, Depends(get_db)]


def get_current_user(
    db: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None:
        raise unauthorized

    user_id = decode_access_token(credentials.credentials)
    if user_id is None:
        raise unauthorized

    user = db.get(User, user_id)
    if user is None:
        raise unauthorized
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def get_current_provider(user: CurrentUser) -> User:
    if user.role is not Role.provider:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="this action requires a provider account",
        )
    return user


CurrentProvider = Annotated[User, Depends(get_current_provider)]


class Pagination:
    def __init__(
        self,
        limit: int = Query(default=20, ge=1),
        offset: int = Query(default=0, ge=0),
    ):
        # Clamp rather than reject: a client asking for too much gets the
        # maximum, which is friendlier than a 422 and still bounds the query.
        self.limit = min(limit, settings.max_page_size)
        self.offset = offset


PageParams = Annotated[Pagination, Depends(Pagination)]
