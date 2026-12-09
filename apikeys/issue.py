"""Issue, list and revoke Buffett Legacy Open KG API keys (for Lightning's team).

    python -m apikeys.issue create --email person@example.com --name "Their project" --use "study notes"
    python -m apikeys.issue list
    python -m apikeys.issue revoke --id <row id>

It reads SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY from the environment. ``create`` prints the new
key once. The table keeps only its hash, so a lost key cannot be shown again: revoke it and create a
new one. Nothing here runs at import time, and the gateway never calls it.

Readers create their own key on https://www.lightningstudios.ai/buffett-legacy/open-kg (the database
function ``buffett_kg_create_key`` in ``schema.sql``). Use this command for keys a team member issues by hand.
"""
from __future__ import annotations

import argparse
import json
import secrets
import sys

import httpx

from . import store

TABLE = "buffett_kg_api_keys"


def new_key() -> str:
    """A random key: the prefix and 40 characters (about 238 bits)."""
    return store.KEY_PREFIX + secrets.token_urlsafe(30)


def _client() -> httpx.Client:
    if not store.configured():
        raise SystemExit("Set SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY first.")
    return httpx.Client(base_url=f"{store.SUPABASE_URL}/rest/v1", headers={**store._headers(), "Prefer": "return=representation"},
                        timeout=15.0)


def create(email: str, name: str | None, use: str | None) -> tuple[str, dict]:
    key = new_key()
    row = {"email": email.strip().lower(), "name": name, "intended_use": use, "key_hash": store.key_hash(key),
           "key_prefix": key[:7], "status": "active"}
    with _client() as c:
        r = c.post(f"/{TABLE}", json=row)
    if r.status_code >= 300:
        raise SystemExit(f"Supabase refused the new key ({r.status_code}). Does {email} already hold an active key?")
    return key, r.json()[0]


def list_keys() -> list[dict]:
    with _client() as c:
        r = c.get(f"/{TABLE}", params={"select": "id,email,name,key_prefix,status,created_at,last_used_at",
                                       "order": "created_at.desc"})
    r.raise_for_status()
    return r.json()


def revoke(row_id: str) -> dict:
    with _client() as c:
        r = c.patch(f"/{TABLE}", params={"id": f"eq.{row_id}"}, json={"status": "revoked"})
    r.raise_for_status()
    rows = r.json()
    if not rows:
        raise SystemExit(f"No key row has the id {row_id}.")
    return rows[0]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m apikeys.issue", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create")
    c.add_argument("--email", required=True)
    c.add_argument("--name")
    c.add_argument("--use", help="what the person will use the key for")
    sub.add_parser("list")
    r = sub.add_parser("revoke")
    r.add_argument("--id", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "create":
        key, row = create(a.email, a.name, a.use)
        print(f"Created key row {row['id']} for {row['email']}.")
        print("Give the person this key now. It is not stored and cannot be shown again:")
        print(key)
    elif a.cmd == "list":
        print(json.dumps(list_keys(), indent=2))
    else:
        row = revoke(a.id)
        print(f"Revoked key row {row['id']}. The gateway rejects it within a minute.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
