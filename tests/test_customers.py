import uuid
import pytest
from app import customers
from app.exceptions import DuplicateEmail, ValidationError, CustomerNotFound


def test_create_and_get_customer():
    c = customers.create_customer("Ali", "Ali@Example.com")
    assert c["email"] == "ali@example.com"
    assert customers.get_customer(c["id"])["name"] == "Ali"

def test_duplicate_email_rejected():
    customers.create_customer("A", "a@x.com")
    with pytest.raises(DuplicateEmail):
        customers.create_customer("B", "a@x.com")

@pytest.mark.parametrize("name,email", [("", "a@x.com"), ("  ", "a@x.com"), ("A", "nope")])
def test_validation(name, email):
    with pytest.raises(ValidationError):
        customers.create_customer(name, email)

def test_create_is_replay_safe_with_same_id():
    cid = uuid.uuid4()
    a = customers.create_customer("A", "a@x.com", cid)
    b = customers.create_customer("A", "a@x.com", cid)   # simulated client retry
    assert a["id"] == b["id"]

def test_unknown_customer():
    with pytest.raises(CustomerNotFound):
        customers.get_customer(uuid.uuid4())
