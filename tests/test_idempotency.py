import threading
from decimal import Decimal
import psycopg
import pytest
from app import accounts, transfers, transaction_retry
from app.exceptions import IdempotencyConflict


def bal(a): return accounts.get_balance(a["id"])["balance"]

def test_first_then_identical_repeat(make_account):
    a, b = make_account("100"), make_account("0")
    t1 = transfers.transfer_money("K", a["id"], b["id"], "30")
    t2 = transfers.transfer_money("K", a["id"], b["id"], "30")
    assert t1["id"] == t2["id"] and t1["replayed"] is False and t2["replayed"] is True
    assert bal(a) == 70 and bal(b) == 30            # applied ONCE

def test_same_key_different_payload_conflicts(make_account):
    a, b = make_account("100"), make_account("0")
    transfers.transfer_money("K", a["id"], b["id"], "30")
    with pytest.raises(IdempotencyConflict):
        transfers.transfer_money("K", a["id"], b["id"], "31")
    with pytest.raises(IdempotencyConflict):
        transfers.transfer_money("K", b["id"], a["id"], "30")
    assert bal(a) == 70 and bal(b) == 30

def test_concurrent_duplicates_apply_once(make_account):
    a, b = make_account("100"), make_account("0")
    results, errors = [], []
    start = threading.Barrier(10)

    def go():
        start.wait()
        try:
            results.append(transfers.transfer_money("SAME", a["id"], b["id"], "10"))
        except Exception as e:      # noqa
            errors.append(e)
    ts = [threading.Thread(target=go) for _ in range(10)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert not errors, errors
    assert len({r["id"] for r in results}) == 1                 # everyone got the same transfer
    assert sum(1 for r in results if not r["replayed"]) == 1    # exactly one real execution
    assert bal(a) == 90 and bal(b) == 10

def test_client_timeout_after_successful_commit(make_account, monkeypatch):
    """The DB commits, but the 'response' is lost (connection error). The retry layer replays
    the same key; the transfer must still be applied exactly once."""
    a, b = make_account("100"), make_account("0")
    real = transaction_retry.run_transaction
    calls = {"n": 0}

    def lossy(fn):
        result = real(fn)                    # committed for real ...
        calls["n"] += 1
        if calls["n"] == 1:
            raise psycopg.OperationalError("simulated: connection reset before response")
        return result
    monkeypatch.setattr(transaction_retry, "run_transaction", lossy)
    t = transfers.transfer_money("LOST", a["id"], b["id"], "25")
    assert calls["n"] == 2 and t["replayed"] is True            # second attempt found the first
    assert bal(a) == 75 and bal(b) == 25
