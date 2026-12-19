import re
import uuid
from psycopg import errors as pgerrors
from psycopg.rows import dict_row

from .exceptions import CustomerNotFound, DuplicateEmail, ValidationError
from .transaction_retry import with_connection_retry

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def create_customer(name: str, email: str, customer_id: uuid.UUID | None = None) -> dict:
    name, email = (name or "").strip(), (email or "").strip().lower()
    if not name:
        raise ValidationError("name must not be empty")
    if not _EMAIL.match(email):
        raise ValidationError("invalid email")
    # The id is chosen BEFORE the retry loop, so a replay after an unknown outcome hits
    # ON CONFLICT (id) and returns the same customer instead of creating a second one.
    cid = customer_id or uuid.uuid4()

    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute(
                "INSERT INTO customers (id, name, email) VALUES (%s,%s,%s) "
                "ON CONFLICT (id) DO NOTHING", (cid, name, email))
            cur.execute("SELECT id, name, email, created_at FROM customers WHERE id=%s", (cid,))
            return cur.fetchone()
    try:
        return with_connection_retry(txn, outcome_may_be_unknown=True)
    except pgerrors.UniqueViolation as exc:          # a DIFFERENT row already owns this email
        raise DuplicateEmail(f"email {email} already registered") from exc


def get_customer(customer_id) -> dict:
    def txn(conn):
        with conn.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT id, name, email, created_at FROM customers WHERE id=%s", (customer_id,))
            return cur.fetchone()
    row = with_connection_retry(txn)
    if row is None:
        raise CustomerNotFound(str(customer_id))
    return row
