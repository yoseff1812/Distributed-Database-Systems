"""
Three DIFFERENT reliability mechanisms live here. Do not mix them up:

 1. Serialization retry  (run_transaction)
      Cause : SQLSTATE 40001 - two transactions conflicted; CockroachDB aborted one.
      Safe  : yes, the transaction was rolled back, nothing was applied.
      Action: re-run the WHOLE transaction function on a fresh transaction after a backoff.

 2. Connection retry     (with_connection_retry)
      Cause : cannot get a connection (node down, HAProxy still marking it down), or the
              connection died mid-transaction.
      Action: wait, get a new connection (HAProxy sends it to a healthy node), run again.
      WARNING: if the connection died mid-transaction we do NOT know whether the transaction
      committed. Re-running is only allowed because every operation we pass in is replay-safe
      (see 3).

 3. Idempotent replay    (not code in this file; it is a property of the operations)
      Every write carries an idempotency key (transfers) or a client-generated UUID
      (customers / accounts). Running the same operation twice has the effect of running it once,
      so mechanism 2 can safely re-run an operation whose outcome is unknown.

HAProxy only routes TCP connections. It never retries SQL. All retrying happens here.
"""
import logging
import random
import time

from psycopg import OperationalError, InterfaceError
from psycopg import errors as pgerrors
from psycopg_pool import PoolTimeout

from . import config
from .database import get_pool
from .exceptions import (DatabaseUnavailable, OutcomeUnknown,
                         TransactionRetriesExhausted)

log = logging.getLogger("bank.retry")


def _backoff(attempt: int) -> float:
    """Exponential backoff with jitter: 0.05s, 0.1s, 0.2s ... capped."""
    delay = min(config.BACKOFF_MAX_SECONDS, config.BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)))
    return random.uniform(delay / 2, delay)


def run_transaction(fn):
    """Mechanism 1. Run fn(conn) as ONE transaction; retry the whole thing on SQLSTATE 40001.

    `with pool.connection()` commits when the block ends normally and rolls back when an
    exception leaves it. COMMIT itself can raise 40001, and that also lands in this except.
    The connection goes back to the pool BEFORE we sleep, so we never hold it while waiting.
    """
    for attempt in range(1, config.SERIALIZATION_MAX_RETRIES + 1):
        try:
            with get_pool().connection() as conn:
                return fn(conn)
        except (pgerrors.SerializationFailure, pgerrors.DeadlockDetected) as exc:
            # 40001 = CockroachDB/PostgreSQL serialization failure. 40P01 = PostgreSQL deadlock victim
            # (never raised by CockroachDB; included so the PostgreSQL logic tests behave). Both mean
            # the whole transaction was rolled back, so re-running it is safe.
            log.info("serialization failure (attempt %d/%d): %s",
                     attempt, config.SERIALIZATION_MAX_RETRIES, str(exc).splitlines()[0])
            if attempt == config.SERIALIZATION_MAX_RETRIES:
                log.error("giving up after %d serialization retries", attempt)
                raise TransactionRetriesExhausted(
                    f"transaction still conflicting after {attempt} attempts") from exc
            time.sleep(_backoff(attempt))


def with_connection_retry(fn, *, outcome_may_be_unknown: bool = False):
    """Mechanism 2. Call run_transaction(fn), reconnecting if the connection fails.

    outcome_may_be_unknown=True is for writes: if we give up after a failure that happened
    while a transaction was in flight, we raise OutcomeUnknown (caller must ask again with the
    same idempotency key) instead of claiming failure.
    """
    ambiguous = False
    for attempt in range(1, config.CONNECTION_MAX_RETRIES + 1):
        try:
            return run_transaction(fn)
        except PoolTimeout as exc:
            # No connection could be obtained, so no transaction was started. Definitely safe.
            log.warning("no connection available (attempt %d): %s", attempt, exc)
        except pgerrors.StatementCompletionUnknown as exc:   # 40003: CockroachDB says "unknown"
            ambiguous = True
            log.warning("statement completion unknown (attempt %d)", attempt)
        except (OperationalError, InterfaceError) as exc:
            # Connection refused / reset / node shut down mid-query. 40001 never gets here
            # because run_transaction converts it to TransactionRetriesExhausted.
            ambiguous = True
            log.warning("connection failure (attempt %d): %s", attempt, str(exc).splitlines()[0])
        if attempt == config.CONNECTION_MAX_RETRIES:
            break
        time.sleep(_backoff(attempt + 2))
    if ambiguous and outcome_may_be_unknown:
        raise OutcomeUnknown(
            "connection lost while the transaction was in flight; it may or may not have "
            "committed. Repeat the request with the SAME idempotency key.")
    raise DatabaseUnavailable("database unavailable after reconnect attempts")
