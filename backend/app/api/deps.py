"""Authentication, RBAC authorization, rate limiting, and scope dependencies."""

from collections import defaultdict, deque
from dataclasses import dataclass
import time
from typing import Callable, Iterable
import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.database import get_db
from app.core.security import decode_token
from app.models import Role, User

bearer_scheme = HTTPBearer(auto_error=False)


@dataclass
class CurrentUserContext:
    user: User
    role_codes: set[str]
    permission_codes: set[str]

    @property
    def is_super_admin(self) -> bool:
        return "super_admin" in self.role_codes

    @property
    def is_worker_only(self) -> bool:
        return self.role_codes == {"worker"}

    def has_permission(self, permission: str) -> bool:
        return self.is_super_admin or permission in self.permission_codes

    def has_any_role(self, roles: Iterable[str]) -> bool:
        return bool(self.role_codes.intersection(set(roles)))


class SlidingWindowRateLimiter:
    """In-memory per-IP rate limiter for sensitive auth endpoints."""

    def __init__(self, max_requests: int = 30, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    def check(self, key: str) -> None:
        now = time.monotonic()
        if len(self._buckets) > 5000:
            cutoff_all = now - self.window_seconds
            stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] < cutoff_all]
            for k in stale:
                del self._buckets[k]
        q = self._buckets[key]
        cutoff = now - self.window_seconds
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= self.max_requests:
            retry_after = max(1, int(self.window_seconds - (now - q[0]))) if q else self.window_seconds
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(retry_after)},
            )
        q.append(now)

    def reset(self) -> None:
        self._buckets.clear()


auth_rate_limiter = SlidingWindowRateLimiter(max_requests=40, window_seconds=60)


def rate_limit_auth(request: Request) -> None:
    client_ip = get_client_ip(request) or "unknown"
    auth_rate_limiter.check(f"auth:{client_ip}")


def get_current_user_ctx(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> CurrentUserContext:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials
    try:
        payload = decode_token(token)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Access token has expired.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.get("type") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )

    sub = payload.get("sub")
    try:
        user_id = uuid.UUID(str(sub))
    except (ValueError, TypeError):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token subject.")

    stmt = (
        select(User)
        .options(
            selectinload(User.roles).selectinload(Role.permissions),
            selectinload(User.mine),
            selectinload(User.department),
            selectinload(User.assigned_location),
        )
        .where(User.id == user_id)
    )
    user = db.scalar(stmt)
    if user is None:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User account not found.")
    if user.status != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"User account is '{user.status}'. Contact an administrator.",
        )

    role_codes = {r.code for r in user.roles}
    permission_codes = {p.code for r in user.roles for p in r.permissions}
    return CurrentUserContext(user=user, role_codes=role_codes, permission_codes=permission_codes)


def require_permissions(*required: str) -> Callable[[CurrentUserContext], CurrentUserContext]:
    def dependency(ctx: CurrentUserContext = Depends(get_current_user_ctx)) -> CurrentUserContext:
        if ctx.is_super_admin:
            return ctx
        missing = [perm for perm in required if perm not in ctx.permission_codes]
        if missing:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Insufficient permissions. Missing: {', '.join(missing)}",
            )
        return ctx

    return dependency


def require_roles(*allowed_roles: str) -> Callable[[CurrentUserContext], CurrentUserContext]:
    allowed = set(allowed_roles)

    def dependency(ctx: CurrentUserContext = Depends(get_current_user_ctx)) -> CurrentUserContext:
        if ctx.is_super_admin or ctx.role_codes.intersection(allowed):
            return ctx
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Access restricted to roles: {', '.join(sorted(allowed))}",
        )

    return dependency


def get_client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None
