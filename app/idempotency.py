"""Helpers for idempotent transfers (the DB-side guard is the UNIQUE index on idempotency_key)."""
import hashlib
from decimal import Decimal


def request_hash(from_account, to_account, amount: Decimal) -> str:
    """Fingerprint of the request parameters. Stored with the first request using a key.
    A later request with the same key but a different fingerprint is a client bug -> 409."""
    raw = f"{from_account}|{to_account}|{amount:.2f}"
    return hashlib.sha256(raw.encode()).hexdigest()
