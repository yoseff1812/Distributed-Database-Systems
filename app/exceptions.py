"""Application-level errors. Each maps to one HTTP status in main.py."""

class BankError(Exception):
    status_code = 400

class ValidationError(BankError):            status_code = 422
class AccountNotFound(BankError):            status_code = 404
class CustomerNotFound(BankError):           status_code = 404
class TransferNotFound(BankError):           status_code = 404
class DuplicateEmail(BankError):             status_code = 409
class InsufficientFunds(BankError):          status_code = 409
class CurrencyMismatch(BankError):           status_code = 409
class IdempotencyConflict(BankError):        status_code = 409   # same key, different payload
class TransactionRetriesExhausted(BankError):status_code = 503   # too many 40001 in a row
class DatabaseUnavailable(BankError):        status_code = 503   # could not (re)connect
class OutcomeUnknown(BankError):             status_code = 503   # transfer may or may not have committed
