"""Tests run against a REAL database given by TEST_DATABASE_URL.

  * CockroachDB (the real target):  postgresql://root@localhost:26257/bank_test?sslmode=disable
  * Fallback used only for logic checks when no cluster is available: a local PostgreSQL.

Safety rule: the database name must end in `_test`, because every test wipes the tables.
"""
import os
import pathlib
import urllib.parse
import psycopg
import pytest

from app import database

TEST_URL = os.getenv("TEST_DATABASE_URL", "postgresql://postgres:pg@localhost:5432/bank_test")
SCHEMA = pathlib.Path(__file__).parent.parent / "db" / "schema.sql"

dbname = urllib.parse.urlparse(TEST_URL).path.lstrip("/")
if not dbname.endswith("_test"):
    raise RuntimeError(f"refusing to run: database '{dbname}' does not end in _test")


@pytest.fixture(scope="session", autouse=True)
def _setup_db():
    database.close_pool()
    database.get_pool(TEST_URL)
    with psycopg.connect(TEST_URL, autocommit=True) as c:
        c.execute("DROP TABLE IF EXISTS transfers; DROP TABLE IF EXISTS accounts; DROP TABLE IF EXISTS customers;")
        c.execute(SCHEMA.read_text())
    yield
    database.close_pool()


@pytest.fixture(autouse=True)
def clean_tables():
    with psycopg.connect(TEST_URL, autocommit=True) as c:
        c.execute("DELETE FROM transfers"); c.execute("DELETE FROM accounts"); c.execute("DELETE FROM customers")
    yield


@pytest.fixture
def raw():
    with psycopg.connect(TEST_URL) as c:
        yield c


@pytest.fixture
def make_account():
    from app import customers, accounts
    n = {"i": 0}

    def _make(balance="1000", currency="EGP"):
        n["i"] += 1
        cust = customers.create_customer(f"T{n['i']}", f"t{n['i']}@x.com")
        return accounts.create_account(cust["id"], balance, currency)
    return _make
