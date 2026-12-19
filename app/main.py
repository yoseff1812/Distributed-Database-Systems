"""REST API (FastAPI). Run:  uvicorn app.main:app --port 8000"""
import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse
import json
from datetime import datetime
from decimal import Decimal
from pydantic import BaseModel

from . import accounts, customers, transfers
from .database import close_pool, get_pool
from .exceptions import BankError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


@asynccontextmanager
async def lifespan(app):
    get_pool()
    yield
    close_pool()


app = FastAPI(title="Distributed Banking System", lifespan=lifespan)


@app.exception_handler(BankError)
async def bank_error_handler(request: Request, exc: BankError):
    return JSONResponse(status_code=exc.status_code,
                        content={"error": type(exc).__name__, "detail": str(exc)})


def _default(o):
    # Money must never become a float: Decimal -> exact string.
    if isinstance(o, (Decimal, uuid.UUID)):
        return str(o)
    if isinstance(o, datetime):
        return o.isoformat()
    raise TypeError(type(o))


def ok(data, status=200):
    return JSONResponse(status_code=status, content=json.loads(json.dumps(data, default=_default)))


class CustomerIn(BaseModel):
    name: str
    email: str
    id: uuid.UUID | None = None        # optional client-chosen id => safe to retry


class AccountIn(BaseModel):
    customer_id: uuid.UUID
    initial_balance: str = "0"
    currency: str = "EGP"
    id: uuid.UUID | None = None


class TransferIn(BaseModel):
    from_account: uuid.UUID
    to_account: uuid.UUID
    amount: str                        # string/decimal text, never float


# NOTE: these handlers are plain `def` (not async) so FastAPI runs them in a thread pool;
# the psycopg calls are blocking.
@app.post("/customers", status_code=201)
def create_customer(body: CustomerIn):
    return ok(customers.create_customer(body.name, body.email, body.id), 201)


@app.post("/accounts", status_code=201)
def create_account(body: AccountIn):
    return ok(accounts.create_account(body.customer_id, body.initial_balance, body.currency, body.id), 201)


@app.get("/accounts/{account_id}")
def balance(account_id: uuid.UUID):
    return ok(accounts.get_balance(account_id))


@app.get("/customers/{customer_id}/accounts")
def customer_accounts(customer_id: uuid.UUID):
    return ok(accounts.get_customer_accounts(customer_id))


@app.post("/transfers")
def transfer(body: TransferIn, idempotency_key: str = Header(..., alias="Idempotency-Key")):
    return ok(transfers.transfer_money(idempotency_key, body.from_account, body.to_account, body.amount))


@app.get("/transfers/{idempotency_key}")
def transfer_status(idempotency_key: str):
    return ok(transfers.get_transfer(idempotency_key=idempotency_key))


@app.get("/accounts/{account_id}/transfers")
def history(account_id: uuid.UUID, limit: int = 50):
    return ok(transfers.get_transfer_history(account_id, limit))


@app.get("/health")
def health():
    return {"status": "ok"}
