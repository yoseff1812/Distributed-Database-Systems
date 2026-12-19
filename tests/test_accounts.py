import uuid
from decimal import Decimal
import pytest
from app import accounts, customers
from app.exceptions import AccountNotFound, CustomerNotFound, ValidationError


def test_create_and_balance():
    c = customers.create_customer("A", "a@x.com")
    a = accounts.create_account(c["id"], "123.45", "egp")
    assert a["balance"] == Decimal("123.45") and a["currency"] == "EGP"
    assert accounts.get_balance(a["id"])["balance"] == Decimal("123.45")

def test_customer_accounts_listing():
    c = customers.create_customer("A", "a@x.com")
    accounts.create_account(c["id"], "1"); accounts.create_account(c["id"], "2", "USD")
    assert len(accounts.get_customer_accounts(c["id"])) == 2

def test_account_for_missing_customer():
    with pytest.raises(CustomerNotFound):
        accounts.create_account(uuid.uuid4(), "1")

def test_missing_account_balance():
    with pytest.raises(AccountNotFound):
        accounts.get_balance(uuid.uuid4())

@pytest.mark.parametrize("bad", ["-1", "abc", "1.234", "NaN", "Infinity"])
def test_bad_initial_balance(bad):
    c = customers.create_customer("A", "a@x.com")
    with pytest.raises(ValidationError):
        accounts.create_account(c["id"], bad)

def test_bad_currency():
    c = customers.create_customer("A", "a@x.com")
    with pytest.raises(ValidationError):
        accounts.create_account(c["id"], "1", "EGYPT")
