import threading
from decimal import Decimal
import pytest
from psycopg import errors as pgerrors
from app import accounts, customers, transfers, transaction_retry, config
from app.exceptions import InsufficientFunds, TransactionRetriesExhausted


def test_concurrent_transfers_conserve_money(make_account):
    accs = [make_account("1000") for _ in range(4)]
    total_before = sum(accounts.get_balance(a["id"])["balance"] for a in accs)
    outcomes = []

    def worker(i):
        for j in range(15):
            src, dst = accs[(i + j) % 4], accs[(i + j + 1) % 4]
            try:
                transfers.transfer_money(f"w{i}-{j}", src["id"], dst["id"], "7.50")
                outcomes.append("ok")
            except InsufficientFunds:
                outcomes.append("nsf")
    ts = [threading.Thread(target=worker, args=(i,)) for i in range(12)]
    [t.start() for t in ts]; [t.join() for t in ts]
    total_after = sum(accounts.get_balance(a["id"])["balance"] for a in accs)
    assert total_after == total_before
    assert all(accounts.get_balance(a["id"])["balance"] >= 0 for a in accs)
    assert outcomes.count("ok") == 12 * 15


def test_no_overdraft_under_contention(make_account):
    a, b = make_account("100"), make_account("0")
    res = []

    def go(i):
        try:
            transfers.transfer_money(f"o{i}", a["id"], b["id"], "10"); res.append(1)
        except InsufficientFunds:
            res.append(0)
    ts = [threading.Thread(target=go, args=(i,)) for i in range(30)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert sum(res) == 10                                  # exactly 100 / 10 succeed
    assert accounts.get_balance(a["id"])["balance"] == 0
    assert accounts.get_balance(b["id"])["balance"] == 100


def test_concurrent_inserts_no_loss_no_duplicates():
    errs = []

    def go(i):
        try:
            c = customers.create_customer(f"C{i}", f"c{i}@x.com")
            accounts.create_account(c["id"], "10")
        except Exception as e:  # noqa
            errs.append(e)
    ts = [threading.Thread(target=go, args=(i,)) for i in range(60)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errs, errs
    from app import database
    with database.get_pool().connection() as c:
        assert c.execute("SELECT count(*) FROM customers").fetchone()[0] == 60
        assert c.execute("SELECT count(*) FROM accounts").fetchone()[0] == 60


# ---- serialization-retry mechanics (deterministic, injected 40001) -----------------------
def _boom(): raise pgerrors.SerializationFailure("restart transaction: injected")

def test_retries_whole_transaction_on_40001(monkeypatch):
    monkeypatch.setattr(transaction_retry, "_backoff", lambda a: 0)
    calls = []

    def fn(conn):
        calls.append(1)
        if len(calls) < 3:
            _boom()
        return "done"
    assert transaction_retry.run_transaction(fn) == "done" and len(calls) == 3

def test_gives_up_after_max_retries(monkeypatch):
    monkeypatch.setattr(transaction_retry, "_backoff", lambda a: 0)
    monkeypatch.setattr(config, "SERIALIZATION_MAX_RETRIES", 3)
    calls = []

    def fn(conn):
        calls.append(1); _boom()
    with pytest.raises(TransactionRetriesExhausted):
        transaction_retry.run_transaction(fn)
    assert len(calls) == 3

def test_unrelated_errors_are_not_retried():
    calls = []

    def fn(conn):
        calls.append(1); raise ValueError("business bug")
    with pytest.raises(ValueError):
        transaction_retry.run_transaction(fn)
    assert len(calls) == 1
