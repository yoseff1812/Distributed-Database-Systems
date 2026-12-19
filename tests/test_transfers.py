import uuid
from decimal import Decimal
import pytest
from app import accounts, transfers
from app.exceptions import (AccountNotFound, CurrencyMismatch, InsufficientFunds,
                            ValidationError, TransferNotFound)


def bal(a): return accounts.get_balance(a["id"])["balance"]

def test_successful_transfer(make_account):
    a, b = make_account("1000"), make_account("50")
    t = transfers.transfer_money("k1", a["id"], b["id"], "1000")
    assert t["status"] == "COMPLETED" and t["replayed"] is False
    assert bal(a) == 0 and bal(b) == Decimal("1050")

def test_insufficient_funds_changes_nothing(make_account):
    a, b = make_account("10"), make_account("0")
    with pytest.raises(InsufficientFunds):
        transfers.transfer_money("k1", a["id"], b["id"], "10.01")
    assert bal(a) == 10 and bal(b) == 0
    with pytest.raises(TransferNotFound):          # the idempotency row rolled back too (atomicity)
        transfers.get_transfer(idempotency_key="k1")

def test_failed_key_can_be_reused_after_funding(make_account):
    a, b = make_account("5"), make_account("0")
    with pytest.raises(InsufficientFunds):
        transfers.transfer_money("k1", a["id"], b["id"], "9")
    from app import database
    with database.get_pool().connection() as c:
        c.execute("UPDATE accounts SET balance=20 WHERE id=%s", (a["id"],))
    assert transfers.transfer_money("k1", a["id"], b["id"], "9")["replayed"] is False

def test_unknown_accounts(make_account):
    a = make_account()
    with pytest.raises(AccountNotFound):
        transfers.transfer_money("k1", a["id"], uuid.uuid4(), "1")
    with pytest.raises(AccountNotFound):
        transfers.transfer_money("k2", uuid.uuid4(), a["id"], "1")
    assert bal(a) == 1000

@pytest.mark.parametrize("amt", ["0", "-5", "abc", "1.001", "NaN"])
def test_invalid_amounts(make_account, amt):
    a, b = make_account(), make_account()
    with pytest.raises(ValidationError):
        transfers.transfer_money("k", a["id"], b["id"], amt)

def test_same_account(make_account):
    a = make_account()
    with pytest.raises(ValidationError):
        transfers.transfer_money("k", a["id"], a["id"], "1")

def test_currency_mismatch(make_account):
    a, b = make_account("100", "EGP"), make_account("100", "USD")
    with pytest.raises(CurrencyMismatch):
        transfers.transfer_money("k", a["id"], b["id"], "1")
    assert bal(a) == 100 and bal(b) == 100

def test_history_and_status(make_account):
    a, b = make_account(), make_account()
    for i in range(3):
        transfers.transfer_money(f"k{i}", a["id"], b["id"], "1")
    assert len(transfers.get_transfer_history(a["id"])) == 3
    assert len(transfers.get_transfer_history(b["id"])) == 3
    assert transfers.get_transfer(idempotency_key="k1")["amount"] == 1
