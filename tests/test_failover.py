"""Connection-failure handling. The unit-style tests inject failures; a real node kill needs the
Docker cluster and is done by scripts/node_failure_test.py (see README)."""
import psycopg
import pytest
from psycopg_pool import PoolTimeout
from app import accounts, transfers, transaction_retry, config
from app.exceptions import DatabaseUnavailable, OutcomeUnknown


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(transaction_retry, "_backoff", lambda a: 0)
    monkeypatch.setattr(config, "CONNECTION_MAX_RETRIES", 3)


def test_reconnects_after_transient_connection_error(monkeypatch):
    calls = {"n": 0}

    def flaky(fn):
        calls["n"] += 1
        if calls["n"] < 3:
            raise psycopg.OperationalError("connection refused")
        return "ok"
    monkeypatch.setattr(transaction_retry, "run_transaction", flaky)
    assert transaction_retry.with_connection_retry(lambda c: None) == "ok" and calls["n"] == 3

def test_pool_timeout_is_database_unavailable(monkeypatch):
    def down(fn): raise PoolTimeout("no connection")
    monkeypatch.setattr(transaction_retry, "run_transaction", down)
    with pytest.raises(DatabaseUnavailable):
        transaction_retry.with_connection_retry(lambda c: None, outcome_may_be_unknown=True)

def test_uncertain_write_reports_outcome_unknown_not_failure(monkeypatch):
    def reset(fn): raise psycopg.OperationalError("server closed the connection unexpectedly")
    monkeypatch.setattr(transaction_retry, "run_transaction", reset)
    with pytest.raises(OutcomeUnknown):
        transaction_retry.with_connection_retry(lambda c: None, outcome_may_be_unknown=True)

def test_unknown_outcome_resolved_by_status_lookup(make_account, monkeypatch):
    """Commit succeeded, every response was lost. Client asks 'what happened to key X?'."""
    a, b = make_account("100"), make_account("0")
    real = transaction_retry.run_transaction

    def lossy(fn):
        real(fn)
        raise psycopg.OperationalError("lost after commit")
    monkeypatch.setattr(transaction_retry, "run_transaction", lossy)
    with pytest.raises(OutcomeUnknown):
        transfers.transfer_money("U1", a["id"], b["id"], "40")
    monkeypatch.setattr(transaction_retry, "run_transaction", real)
    assert transfers.get_transfer(idempotency_key="U1")["status"] == "COMPLETED"
    assert transfers.transfer_money("U1", a["id"], b["id"], "40")["replayed"] is True
    assert accounts.get_balance(a["id"])["balance"] == 60       # still applied once
