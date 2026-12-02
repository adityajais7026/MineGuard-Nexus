"""Authentication, RBAC authorization, rate limiting, and scope dependencies."""

from collections import defaultdict, deque
from dataclasses import dataclass
import ipaddress
import os
import time
from typing import Callable, Iterable
import uuid

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import decode_token
from app.models import Role, User

bearer_scheme = HTTPBearer(auto_error=False)


def is_demo_user(user: User) -> bool:
    """Return True if the user account is a demonstration account or belongs to a demo mine."""
    email = (user.email or "").strip().lower()
    emp = (user.employee_code or "").strip().upper()
    if (
        email.endswith("@mineguard.demo")
        or email.endswith("@demo.mineguard.example.com")
        or emp.startswith("DEMO-EMP-")
    ):
        return True
    if user.mine is not None and bool(user.mine.is_demo):
        return True
    return False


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

    @property
    def is_demo_user(self) -> bool:
        return is_demo_user(self.user)

    def has_permission(self, permission: str) -> bool:
        return self.is_super_admin or permission in self.permission_codes

    def has_any_role(self, roles: Iterable[str]) -> bool:
        return bool(self.role_codes.intersection(set(roles)))


def ensure_demo_target_user(ctx: CurrentUserContext, target: User) -> None:
    """Prevent demonstration accounts from assigning workflows or notifications to real user accounts."""
    if ctx.is_demo_user and not is_demo_user(target):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Demonstration accounts can only assign tasks to demonstration personnel.",
        )


class SlidingWindowRateLimiter:
    """In-memory per-IP rate limiter for sensitive auth endpoints."""

    def __init__(self, max_requests: int | None = None, window_seconds: int | None = None) -> None:
        self._max_requests_override: int | None = max_requests
        self._window_seconds_override: int | None = window_seconds
        self._buckets: dict[str, deque[float]] = defaultdict(deque)

    @property
    def max_requests(self) -> int:
        if self._max_requests_override is not None:
            return self._max_requests_override
        return max(1, int(get_settings().AUTH_RATE_LIMIT_MAX_REQUESTS))

    @max_requests.setter
    def max_requests(self, value: int | None) -> None:
        self._max_requests_override = value

    @property
    def window_seconds(self) -> int:
        if self._window_seconds_override is not None:
            return self._window_seconds_override
        return max(1, int(get_settings().AUTH_RATE_LIMIT_WINDOW_SECONDS))

    @window_seconds.setter
    def window_seconds(self, value: int | None) -> None:
        self._window_seconds_override = value

    def check(self, key: str) -> None:
        limit = self.max_requests
        window = self.window_seconds
        now = time.monotonic()
        if len(self._buckets) > 5000:
            cutoff_all = now - window
            stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] < cutoff_all]
            for k in stale:
                del self._buckets[k]
        q = self._buckets[key]
        cutoff = now - window
        while q and q[0] < cutoff:
            q.popleft()
        if len(q) >= limit:
            retry_after = max(1, int(window - (now - q[0]))) if q else window
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait before trying again.",
                headers={"Retry-After": str(retry_after)},
            )
        q.append(now)

    def reset(self) -> None:
        self._buckets.clear()


auth_rate_limiter = SlidingWindowRateLimiter()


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


def _parse_ip(raw: str | None) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    if not raw:
        return None
    candidate = raw.strip()
    if not candidate:
        return None
    if candidate.startswith("[") and "]" in candidate:
        candidate = candidate[1 : candidate.index("]")]
    elif candidate.count(":") == 1 and "." in candidate:
        candidate = candidate.split(":", 1)[0]
    try:
        return ipaddress.ip_address(candidate)
    except ValueError:
        return None


def _parse_trusted_proxy_entries(
    raw: str,
) -> tuple[list[ipaddress.IPv4Network | ipaddress.IPv6Network], set[str]]:
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    literals: set[str] = set()
    for part in (raw or "").split(","):
        token = part.strip()
        if not token or token == "*":
            # Never blindly wildcard-trust arbitrary client-supplied proxy headers
            continue
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            literals.add(token)
    return networks, literals


def _is_trusted_proxy(
    peer_host: str | None,
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
    literals: set[str],
) -> bool:
    if not peer_host:
        return False
    ip_obj = _parse_ip(peer_host)
    if ip_obj is not None:
        return any(ip_obj in net for net in networks)
    return peer_host in literals


def get_client_ip(request: Request) -> str | None:
    """Resolve verified client IP, honoring proxy headers ONLY from trusted proxy sources."""
    peer_host = request.client.host if request.client else None
    settings = get_settings()
    networks, literals = _parse_trusted_proxy_entries(settings.TRUSTED_PROXY_IPS)

    # On Render's managed ingress (Cloudflare -> Render proxy), True-Client-IP / CF-Connecting-IP
    # are overwritten at the edge with the authentic visitor IP.
    if os.getenv("RENDER", "").strip().lower() in {"1", "true", "yes"}:
        for edge_hdr in ("true-client-ip", "cf-connecting-ip"):
            edge_ip = _parse_ip(request.headers.get(edge_hdr))
            if edge_ip is not None:
                return str(edge_ip)

    # Fail closed: ignore forwarded headers unless the immediate TCP peer is a trusted proxy
    if not _is_trusted_proxy(peer_host, networks, literals):
        return peer_host

    explicit_header = (settings.TRUSTED_CLIENT_IP_HEADER or "").strip().lower()
    if explicit_header:
        hdr_ip = _parse_ip(request.headers.get(explicit_header))
        if hdr_ip is not None:
            return str(hdr_ip)

    # Walk X-Forwarded-For from right to left, skipping trusted proxy hops so spoofed left entries are ignored
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        entries = [part.strip() for part in forwarded.split(",") if part.strip()]
        all_trusted_valid = bool(entries)
        for raw_hop in reversed(entries):
            hop_ip = _parse_ip(raw_hop)
            if hop_ip is None:
                all_trusted_valid = False
                break
            if not any(hop_ip in net for net in networks):
                return str(hop_ip)
        if all_trusted_valid:
            first_ip = _parse_ip(entries[0])
            if first_ip is not None:
                return str(first_ip)

    return peer_host
