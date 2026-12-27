import os
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError
from app.security.rate_limit import (
    RateLimitMiddleware,
    RedisRateLimiter,
    configured_limiter,
)


def test_deployed_environments_require_shared_store(monkeypatch):
    monkeypatch.delenv("RATE_LIMIT_REDIS_URL", raising=False)
    for env in ["staging", "production"]:
        monkeypatch.setenv("APP_ENV", env)
        with pytest.raises(RuntimeError, match="RATE_LIMIT_REDIS_URL"):
            configured_limiter()


def sample_app(limiter):
    app = FastAPI()
    app.state.rate_limiter = limiter
    app.add_middleware(RateLimitMiddleware)

    @app.get("/health")
    @app.get("/ready")
    @app.get("/resource")
    @app.post("/auth/login")
    def endpoint():
        return {"ok": True}

    return app


def test_rejected_request_does_not_reach_handler_and_has_retry_after():
    limiter = Mock()
    limiter.check.return_value = 37
    with TestClient(sample_app(limiter)) as client:
        response = client.post("/auth/login", headers={"X-Forwarded-For": "forged"})
        assert response.status_code == 429
        assert response.headers["Retry-After"] == "37"
        limiter.check.assert_called_once_with("testclient", True)
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200
        assert limiter.check.call_count == 1


def test_store_outage_fails_closed():
    limiter = Mock()
    limiter.check.side_effect = ConnectionError("private connection information")
    with TestClient(sample_app(limiter)) as client:
        response = client.get("/resource")
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
        assert "private" not in response.text


@pytest.mark.skipif(
    os.getenv("CRM_RUN_INTEGRATION") != "1", reason="Requires disposable Redis"
)
def test_shared_atomic_limits_survive_client_recreation_and_expire():
    namespace = "test:rate:" + uuid4().hex

    def build():
        return RedisRateLimiter(
            "redis://127.0.0.1:16379/0",
            api_limit=20,
            login_limit=3,
            namespace=namespace,
        )

    first, second = build(), build()
    try:
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(
                pool.map(
                    lambda i: (first if i % 2 else second).check("peer"), range(50)
                )
            )
        assert results.count(0) == 20
        assert all(1 <= r <= 60 for r in results if r)
        first.close()
        first = build()
        assert first.check("peer") > 0
        assert [first.check("login-peer", True) for _ in range(3)] == [0, 0, 0]
        assert second.check("login-peer", True) > 0
        assert second.check("different-peer") == 0
        keys = list(second.client.scan_iter(match=namespace + ":*"))
        assert keys
        assert all(0 < second.client.ttl(k) <= 60 for k in keys)
        # Force expiry via Redis itself, without sleep or mutating real counters.
        for key in keys:
            second.client.expire(key, 0)
        assert first.check("peer") == 0
    finally:
        keys = list(second.client.scan_iter(match=namespace + ":*"))
        if keys:
            second.client.delete(*keys)
        first.close()
        second.close()
