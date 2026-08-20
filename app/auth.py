"""Webhook authentication for the exercise.

The shared token keeps the local simulator compatible. Provider-style signed
requests are also accepted using HMAC-SHA256 over ``timestamp.raw_body`` with
a short replay window.
"""

import hashlib
import hmac
import time

from fastapi import Header, HTTPException, Request

WEBHOOK_TOKEN = "dev-webhook-secret"
WEBHOOK_SIGNING_SECRET = "dev-webhook-signing-secret"
SIGNATURE_TOLERANCE_SECONDS = 300


async def require_webhook_token(
    request: Request,
    x_webhook_token: str = Header(default=""),
    x_webhook_signature: str = Header(default=""),
    x_webhook_timestamp: str = Header(default=""),
) -> str:
    if hmac.compare_digest(x_webhook_token, WEBHOOK_TOKEN):
        return "token"

    if not x_webhook_signature or not x_webhook_timestamp:
        raise HTTPException(status_code=401, detail="invalid or missing webhook authentication")

    try:
        timestamp = int(x_webhook_timestamp)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="invalid webhook timestamp") from exc

    if abs(time.time() - timestamp) > SIGNATURE_TOLERANCE_SECONDS:
        raise HTTPException(status_code=401, detail="expired webhook signature")

    expected = hmac.new(
        WEBHOOK_SIGNING_SECRET.encode(),
        f"{timestamp}.".encode() + await request.body(),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(x_webhook_signature, expected):
        raise HTTPException(status_code=401, detail="invalid webhook signature")
    return "signature"
