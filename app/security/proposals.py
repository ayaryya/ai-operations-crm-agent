"""Single-use assistant proposals. Store only digests, never the CRM arguments."""

import hashlib
import json
import os
import secrets
import time
from threading import Lock

from fastapi import HTTPException
from redis.exceptions import RedisError

TTL = 300
_local = {}
_lock = Lock()


def proposal(user_id, action, client, token=None):
    issuing = token is None
    if issuing:
        token = secrets.token_urlsafe(32)
    payload = json.dumps([user_id, token, action], sort_keys=True, allow_nan=False)
    key = "crm:proposal:" + hashlib.sha256(payload.encode()).hexdigest()
    if client is not None:
        try:
            if issuing:
                client.set(key, "1", ex=TTL)
                return token
            valid = client.getdel(key) is not None
        except RedisError as exc:
            raise HTTPException(503, "Confirmation store unavailable") from exc
    elif os.getenv("APP_ENV", "development") in {"test", "development"}:
        with _lock:
            now = time.monotonic()
            if issuing:
                for old in list(_local):
                    if _local[old] <= now:
                        del _local[old]
                if len(_local) >= 4096:
                    raise HTTPException(503, "Too many pending confirmations")
                _local[key] = now + TTL
                return token
            valid = _local.pop(key, 0) > now
    else:
        raise HTTPException(503, "Confirmation store unavailable")
    if not valid:
        raise HTTPException(409, "Invalid or expired proposal. Ask again.")
