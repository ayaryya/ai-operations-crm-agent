"""Shared rate limits. Trust only the ASGI peer, never forwarded headers here."""

import hashlib
import os
from redis import Redis
from redis.exceptions import RedisError
from redis.retry import Retry
from redis.backoff import NoBackoff
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

SCRIPT = """
local retry = 0
for i, key in ipairs(KEYS) do
    local count = redis.call('INCR', key)
    if count == 1 then redis.call('EXPIRE', key, ARGV[1]) end
    local ttl = redis.call('TTL', key)
    if ttl < 0 then
        redis.call('EXPIRE', key, ARGV[1])
        ttl = tonumber(ARGV[1])
    end
    if count > tonumber(ARGV[i+1]) then retry = math.max(retry, ttl, 1) end
end
return retry
"""


class RedisRateLimiter:
    def __init__(
        self, url, api_limit=120, login_limit=10, window=60, namespace="crm:rate:v1"
    ):
        if min(api_limit, login_limit, window) < 1:
            raise ValueError("Rate limits and window must be positive")
        self.client = Redis.from_url(
            url,
            socket_connect_timeout=2,
            socket_timeout=2,
            retry=Retry(NoBackoff(), 0),
            max_connections=32,
        )
        self.api_limit, self.login_limit, self.window = api_limit, login_limit, window
        self.namespace = namespace

    def check(self, peer, login=False):
        digest = hashlib.sha256(peer.encode()).hexdigest()
        keys = [f"{self.namespace}:api:{digest}"]
        limits = [self.api_limit]
        if login:
            keys.append(f"{self.namespace}:login:{digest}")
            limits.append(self.login_limit)
        return int(self.client.eval(SCRIPT, len(keys), *keys, self.window, *limits))

    def ping(self):
        return self.client.ping()

    def close(self):
        self.client.close()


def configured_limiter():
    url = os.getenv("RATE_LIMIT_REDIS_URL")
    if not url:
        if os.getenv("APP_ENV") in {"local", "staging", "production"}:
            raise RuntimeError(
                "RATE_LIMIT_REDIS_URL is required in staging and production"
            )
        return None
    return RedisRateLimiter(
        url,
        api_limit=int(os.getenv("RATE_LIMIT_API_PER_MINUTE", "120")),
        login_limit=int(os.getenv("RATE_LIMIT_LOGIN_PER_MINUTE", "10")),
    )


class RateLimitMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] in {"/health", "/ready"}:
            return await self.app(scope, receive, send)
        limiter = getattr(scope["app"].state, "rate_limiter", None)
        if limiter is None:
            return await self.app(scope, receive, send)
        peer = (scope.get("client") or ("unknown", 0))[0]
        try:
            retry = await run_in_threadpool(
                limiter.check,
                peer,
                scope["path"].rstrip("/") in {"/auth/login", "/auth/password"},
            )
        except RedisError:
            response = JSONResponse(
                {"detail": "Request protection temporarily unavailable."},
                status_code=503,
                headers={"Retry-After": "5"},
            )
            return await response(scope, receive, send)
        if retry:
            response = JSONResponse(
                {"detail": "Too many requests. Please retry later."},
                status_code=429,
                headers={"Retry-After": str(retry)},
            )
            return await response(scope, receive, send)
        await self.app(scope, receive, send)
