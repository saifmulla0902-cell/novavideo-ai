from collections import deque
import threading
import time

from fastapi import Depends, HTTPException, Request, status

from app.core.security import AuthenticatedUser, get_current_user


class SlidingWindowRateLimiter:
    """Thread-safe in-memory per-user sliding window burst rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, str], deque[float]] = {}

    def check(self, key: str, scope: str, *, limit: int, window_seconds: int = 60) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        cutoff = now - window_seconds
        bucket_key = (scope, key)
        with self._lock:
            if len(self._buckets) > 500:
                stale_keys = [
                    k
                    for k, entries in self._buckets.items()
                    if not entries or entries[-1] <= cutoff
                ]
                for stale_k in stale_keys:
                    del self._buckets[stale_k]
            dq = self._buckets.get(bucket_key)
            if dq is None:
                dq = deque()
                self._buckets[bucket_key] = dq
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])) + 1)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=(
                        "Too many requests in a short time. Please wait a moment and try again."
                    ),
                    headers={"Retry-After": str(retry_after)},
                )
            dq.append(now)


def _get_app_limiter(request: Request) -> SlidingWindowRateLimiter:
    limiter = getattr(request.app.state, "_rate_limiter", None)
    if limiter is None:
        limiter = SlidingWindowRateLimiter()
        request.app.state._rate_limiter = limiter
    return limiter


def enforce_generation_rate_limit(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    """Allow up to 30 generation submissions per 60 seconds per user."""
    _get_app_limiter(request).check(
        str(current_user.user_id), "generation", limit=30, window_seconds=60
    )


def enforce_prompt_rate_limit(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    """Allow up to 40 prompt helper requests per 60 seconds per user."""
    _get_app_limiter(request).check(
        str(current_user.user_id), "prompt", limit=40, window_seconds=60
    )


def enforce_auth_sync_rate_limit(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    """Allow up to 30 profile/wallet sync requests per 60 seconds per user."""
    _get_app_limiter(request).check(
        str(current_user.user_id), "auth_sync", limit=30, window_seconds=60
    )


def enforce_settings_rate_limit(
    request: Request,
    current_user: AuthenticatedUser = Depends(get_current_user),
) -> None:
    """Allow up to 20 user settings mutations per 60 seconds per user."""
    _get_app_limiter(request).check(
        str(current_user.user_id), "settings", limit=20, window_seconds=60
    )
