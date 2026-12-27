import json
from unittest.mock import Mock
import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from app.security.audit import AuditMiddleware, ReadOnlyMiddleware
from app.security.rate_limit import RateLimitMiddleware


def build_app():
    app = FastAPI()

    @app.post("/items/{item_id}")
    def update(item_id: int, request: Request):
        request.state.audit_actor = "user:7"
        return {"changed": True}

    @app.get("/items/{item_id}")
    def read(item_id: int):
        return {"id": item_id}

    @app.post("/auth/login")
    def login():
        return {"login": True}

    app.add_middleware(ReadOnlyMiddleware)
    app.add_middleware(RateLimitMiddleware)
    app.add_middleware(AuditMiddleware)
    return app


def test_audit_records_identity_and_template_without_secrets(monkeypatch):
    log = Mock()
    monkeypatch.setattr("app.security.audit.logger.info", log)
    with TestClient(build_app()) as client:
        response = client.post(
            "/items/42?token=query-secret",
            json={"password": "body-secret"},
            headers={"Authorization": "Bearer header-secret", "X-Request-ID": "forged"},
        )
    record = json.loads(log.call_args.args[0])
    assert record["actor"] == "user:7"
    assert record["route"] == "/items/{item_id}"
    assert record["resource_ids"] == {"item_id": 42}
    assert record["status"] == 200
    assert record["request_id"] == response.headers["x-request-id"] != "forged"
    assert all(
        secret not in log.call_args.args[0]
        for secret in ["query-secret", "body-secret", "header-secret"]
    )


def test_read_only_blocks_changes_but_allows_login_and_reads(monkeypatch):
    monkeypatch.setenv("CRM_READ_ONLY", "true")
    log = Mock()
    monkeypatch.setattr("app.security.audit.logger.info", log)
    with TestClient(build_app()) as client:
        response = client.post("/items/42")
        assert response.status_code == 503
        assert "x-request-id" in response.headers
        assert json.loads(log.call_args.args[0])["status"] == 503
        assert client.get("/items/42").status_code == 200
        assert client.post("/auth/login").status_code == 200


def test_audit_covers_rate_limit_rejections(monkeypatch):
    app = build_app()
    app.state.rate_limiter = Mock()
    app.state.rate_limiter.check.return_value = 10
    log = Mock()
    monkeypatch.setattr("app.security.audit.logger.info", log)
    with TestClient(app) as client:
        assert client.post("/items/42").status_code == 429
    record = json.loads(log.call_args.args[0])
    assert record["status"] == 429
    assert record["actor"] == "anonymous"


def test_unhandled_error_has_trace_id_without_exception_details(monkeypatch):
    app = build_app()

    @app.get("/crash")
    def crash():
        raise RuntimeError("sensitive-internal-value")

    log = Mock()
    monkeypatch.setattr("app.security.audit.logger.info", log)
    with TestClient(app) as client:
        response = client.get("/crash")
    assert response.status_code == 500
    record = json.loads(log.call_args.args[0])
    assert record["request_id"] == response.headers["x-request-id"]
    assert record["error_type"] == "RuntimeError"
    assert "sensitive-internal-value" not in response.text + log.call_args.args[0]
