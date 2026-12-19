"""Schema constraints, tested directly in SQL (bypassing the application checks)."""
import uuid
import psycopg
import pytest
from psycopg import errors as E


def _acct(raw, bal=100):
    cid = uuid.uuid4(); aid = uuid.uuid4()
    raw.execute("INSERT INTO customers (id,name,email) VALUES (%s,'n',%s)", (cid, f"{cid}@x.com"))
    raw.execute("INSERT INTO accounts (id,customer_id,balance) VALUES (%s,%s,%s)", (aid, cid, bal))
    raw.commit()
    return aid

def test_negative_balance_blocked(raw):
    with pytest.raises(E.CheckViolation):
        _acct(raw, -1)

def test_fk_account_needs_customer(raw):
    with pytest.raises(E.ForeignKeyViolation):
        raw.execute("INSERT INTO accounts (customer_id) VALUES (%s)", (uuid.uuid4(),)); raw.commit()

def test_transfer_constraints(raw):
    a, b = _acct(raw), _acct(raw)
    ins = "INSERT INTO transfers (idempotency_key,request_hash,from_account,to_account,amount) VALUES (%s,'h',%s,%s,%s)"
    for args, exc in [(("k1", a, a, 5), E.CheckViolation), (("k2", a, b, 0), E.CheckViolation),
                      (("k3", a, b, -5), E.CheckViolation), (("k4", a, uuid.uuid4(), 5), E.ForeignKeyViolation)]:
        with pytest.raises(exc):
            raw.execute(ins, args)
        raw.rollback()
    raw.execute(ins, ("dup", a, b, 5)); raw.commit()
    with pytest.raises(E.UniqueViolation):
        raw.execute(ins, ("dup", a, b, 5))
    raw.rollback()

def test_bad_currency_format_blocked(raw):
    cid = uuid.uuid4()
    raw.execute("INSERT INTO customers (id,name,email) VALUES (%s,'n','c@x.com')", (cid,)); raw.commit()
    with pytest.raises(E.CheckViolation):
        raw.execute("INSERT INTO accounts (customer_id,currency) VALUES (%s,'egp')", (cid,)); raw.commit()
