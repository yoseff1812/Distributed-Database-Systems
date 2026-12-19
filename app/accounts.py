import uuid
from decimal import Decimal, InvalidOperation
from psycopg import errors as pgerrors
from psycopg.rows import dict_row

from .exceptions import AccountNotFound, CustomerNotFound, ValidationError
from .transaction_retry import with_connection_retry


def parse_money(value, *, allow_zero=False) -> Decimal:
    """Strict money parsing: finite, at most 2 decimals, positive (or >= 0)."""
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValidationError("amount is not a valid number")
    if not d.is_finite():
        raise ValidationError("amount must be finite")
    if d != d.quantize(Decimal("0.01")):
        raise ValidationError("amount may have at most 2 decimal places")
    if d < 0 or (d == 0 and not allow_zero):
        raise ValidationError("amount must be positive")
    if d >= Decimal("1e16"):
        raise ValidationError("amount too large")
    return d.quantize(Decimal("0.01"))


def create_account(customer_id, initial_balance="0", currency="EGP",
                   account_id: uuid.UUID | None = None) -> dict:
    balance = parse_money(initial_balance, allow_zero=True)
    currency = (currency or "").strip().upper()
    if len(currency) != 3 or not currency.isalpha():
        raise ValidationError("currency must be a 3-letter code")
    aid = account_id or uuid.uuid4()       # chosen outside the retry loop -> replay-safe

    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "INSERT INTO accounts (id, customer_id, balance, currency) VALUES (%s,%s,%s,%s) "
                "ON CONFLICT (id) DO NOTHING", (aid, customer_id, balance, currency))
            cur.execute("SELECT id, customer_id, balance, currency, created_at "
                        "FROM accounts WHERE id=%s", (aid,))
            return cur.fetchone()
    try:
        return with_connection_retry(txn, outcome_may_be_unknown=True)
    except pgerrors.ForeignKeyViolation as exc:
        raise CustomerNotFound(str(customer_id)) from exc


def get_balance(account_id) -> dict:
    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id, balance, currency FROM accounts WHERE id=%s", (account_id,))
            return cur.fetchone()
    row = with_connection_retry(txn)
    if row is None:
        raise AccountNotFound(str(account_id))
    return row


def get_customer_accounts(customer_id) -> list[dict]:
    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id, balance, currency, created_at FROM accounts "
                        "WHERE customer_id=%s ORDER BY created_at", (customer_id,))
            return cur.fetchall()
    return with_connection_retry(txn)
