"""Money transfers: atomic, concurrency-safe and idempotent."""
import uuid
from psycopg import errors as pgerrors
from psycopg.rows import dict_row

from .accounts import parse_money
from .exceptions import (AccountNotFound, CurrencyMismatch, IdempotencyConflict,
                         InsufficientFunds, TransferNotFound, ValidationError)
from .idempotency import request_hash
from .transaction_retry import with_connection_retry

_COLS = "id, idempotency_key, from_account, to_account, amount, status, created_at"


def _as_uuid(value, field):
    try:
        return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))
    except ValueError:
        raise ValidationError(f"{field} is not a valid UUID")


def transfer_money(idempotency_key: str, from_account, to_account, amount) -> dict:
    """Move `amount` from one account to another exactly once per idempotency key.

    Returns the transfer row plus `replayed` (True when this key had already been processed).
    """
    key = (idempotency_key or "").strip()
    if not key or len(key) > 200:
        raise ValidationError("idempotency key is required (1-200 chars)")
    src, dst = _as_uuid(from_account, "from_account"), _as_uuid(to_account, "to_account")
    if src == dst:
        raise ValidationError("cannot transfer to the same account")
    amt = parse_money(amount)
    fingerprint = request_hash(src, dst, amt)

    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            # STEP 1 - lock both account rows in a fixed order (by id). Opposite transfers
            # A->B and B->A then queue behind each other instead of deadlocking/conflicting.
            # (Locking BEFORE inserting the transfer also avoids a lock-upgrade deadlock caused
            # by the foreign-key check on PostgreSQL.)
            cur.execute("SELECT id, currency FROM accounts WHERE id IN (%s,%s) ORDER BY id FOR UPDATE",
                        (src, dst))
            found = {r["id"]: r["currency"] for r in cur.fetchall()}
            for acc in (src, dst):
                if acc not in found:
                    raise AccountNotFound(str(acc))
            if found[src] != found[dst]:
                raise CurrencyMismatch(f"{found[src]} vs {found[dst]}")

            # STEP 2 - claim the idempotency key INSIDE the money transaction.
            # The unique index makes this the single point of truth even for simultaneous
            # duplicates; if the transaction later fails, this row disappears with the rollback.
            cur.execute(
                "INSERT INTO transfers (idempotency_key, request_hash, from_account, to_account, amount) "
                "VALUES (%s,%s,%s,%s,%s) ON CONFLICT (idempotency_key) DO NOTHING "
                f"RETURNING {_COLS}", (key, fingerprint, src, dst, amt))
            created = cur.fetchone()

            if created is None:
                # Key already used (committed earlier, or a concurrent duplicate won the race).
                cur.execute(f"SELECT {_COLS}, request_hash FROM transfers WHERE idempotency_key=%s", (key,))
                old = cur.fetchone()
                if old["request_hash"] != fingerprint:
                    raise IdempotencyConflict("idempotency key was already used with different parameters")
                old.pop("request_hash")
                old["replayed"] = True
                return old

            # STEP 3 - conditional debit: the balance check and the update are ONE statement,
            # so there is no read-then-write race. 0 rows updated => not enough money.
            cur.execute("UPDATE accounts SET balance = balance - %s "
                        "WHERE id=%s AND balance >= %s RETURNING id", (amt, src, amt))
            if cur.fetchone() is None:
                raise InsufficientFunds("insufficient funds")
            cur.execute("UPDATE accounts SET balance = balance + %s WHERE id=%s", (amt, dst))

            created["replayed"] = False
            return created           # commit happens when run_transaction leaves its `with`

    try:
        return with_connection_retry(txn, outcome_may_be_unknown=True)
    except pgerrors.ForeignKeyViolation as exc:     # from_account/to_account does not exist
        raise AccountNotFound("one of the accounts does not exist") from exc


def get_transfer(idempotency_key: str | None = None, transfer_id=None) -> dict:
    """Retrieve a transfer's status by idempotency key or id (used by clients to resolve
    'did my request go through?' after a timeout)."""
    if idempotency_key is None and transfer_id is None:
        raise ValidationError("idempotency_key or transfer_id required")

    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            if idempotency_key is not None:
                cur.execute(f"SELECT {_COLS} FROM transfers WHERE idempotency_key=%s", (idempotency_key,))
            else:
                cur.execute(f"SELECT {_COLS} FROM transfers WHERE id=%s", (transfer_id,))
            return cur.fetchone()
    row = with_connection_retry(txn)
    if row is None:
        raise TransferNotFound(str(idempotency_key or transfer_id))
    return row


def get_transfer_history(account_id, limit: int = 50) -> list[dict]:
    limit = max(1, min(int(limit), 500))

    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            # Two indexed lookups merged, instead of "WHERE from=? OR to=?" which cannot use both indexes well.
            cur.execute(
                f"SELECT * FROM ("
                f" (SELECT {_COLS} FROM transfers WHERE from_account=%s ORDER BY created_at DESC LIMIT %s)"
                f" UNION ALL"
                f" (SELECT {_COLS} FROM transfers WHERE to_account=%s ORDER BY created_at DESC LIMIT %s)"
                f") t ORDER BY created_at DESC LIMIT %s",
                (account_id, limit, account_id, limit, limit))
            return cur.fetchall()
    return with_connection_retry(txn)
