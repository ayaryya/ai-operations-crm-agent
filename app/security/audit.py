"""Request metadata only; this is not a transactional database change history."""

import json
import logging
import os
import re
import time
from datetime import datetime, timezone
from uuid import uuid4
from starlette.responses import JSONResponse

logger = logging.getLogger("crm.audit")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.propagate = False


class AuditMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request_id = uuid4().hex
        state = scope.setdefault("state", {})
        state["request_id"] = request_id
        started, status, error = time.monotonic(), 500, None
        response_started = False

        async def capture(message):
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status = message["status"]
                message = dict(message)
                message["headers"] = list(message.get("headers", [])) + [
                    (b"x-request-id", request_id.encode())
                ]
            await send(message)

        try:
            await self.app(scope, receive, capture)
        except Exception as exc:
            error = type(exc).__name__
            if response_started:
                raise
            await JSONResponse({"detail": "Internal server error."}, status_code=500)(
                scope, receive, capture
            )
        finally:
            if scope["path"] not in {"/health", "/ready"} or status >= 400:
                record = {
                    "event": "http_request",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "request_id": request_id,
                    "method": scope["method"],
                    "route": getattr(
                        scope.get("route"), "path", "unmatched_or_blocked"
                    ),
                    "actor": state.get("audit_actor", "anonymous"),
                    "status": status,
                    "duration_ms": round((time.monotonic() - started) * 1000, 2),
                    "resource_ids": {
                        k: int(v)
                        for k, v in scope.get("path_params", {}).items()
                        if k.endswith("_id") and re.fullmatch(r"[0-9]{1,18}", str(v))
                    },
                }
                if error:
                    record["error_type"] = error
                logger.info(json.dumps(record, separators=(",", ":")))


class ReadOnlyMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] == "http"
            and os.getenv("CRM_READ_ONLY", "false").lower() == "true"
            and scope["method"] not in {"GET", "HEAD", "OPTIONS"}
            and not (
                scope["method"] == "POST" and scope["path"].rstrip("/") == "/auth/login"
            )
        ):
            return await JSONResponse(
                {"detail": "CRM is temporarily in read-only mode."}, status_code=503
            )(scope, receive, send)
        await self.app(scope, receive, send)
