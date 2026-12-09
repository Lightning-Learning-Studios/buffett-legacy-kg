"""Supabase-backed checks for Buffett Legacy Open KG API keys.

The key table stores only a sha256 hash of each key (``apikeys/schema.sql``). The gateway sends the
key to one RPC, which hashes it, finds an active row, updates ``last_used_at`` and returns the row id.
The key never appears in a URL or a log.
"""
from __future__ import annotations

import hashlib
import os

import httpx

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
VALIDATE_RPC = "validate_buffett_kg_api_key"
KEY_PREFIX = "bk_"
_TIMEOUT = 10.0


def configured() -> bool:
    return bool(SUPABASE_URL and SERVICE_ROLE_KEY)


def key_hash(api_key: str) -> str:
    """The value the table stores for a key. The RPC computes the same hash in SQL."""
    return hashlib.sha256(api_key.encode()).hexdigest()


def _headers() -> dict[str, str]:
    return {
        "apikey": SERVICE_ROLE_KEY,
        "Authorization": f"Bearer {SERVICE_ROLE_KEY}",
        "Content-Type": "application/json",
    }


async def lookup_key_id(api_key: str) -> str | None:
    """The key's row id when the key is active, else None. Fails closed."""
    if not api_key or not api_key.startswith(KEY_PREFIX) or len(api_key) > 200 or not configured():
        return None
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(
                f"{SUPABASE_URL}/rest/v1/rpc/{VALIDATE_RPC}",
                headers=_headers(),
                json={"p_api_key": api_key},
            )
            if response.status_code != 200:
                return None
            rows = response.json()
            if not rows:
                return None
            row = rows[0] if isinstance(rows, list) else rows
            return str(row.get("key_id") or row.get("id") or "") or None
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return None


async def validate_key(api_key: str) -> bool:
    """Fail closed unless an active key can be confirmed."""
    return await lookup_key_id(api_key) is not None
