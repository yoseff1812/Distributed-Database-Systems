-- Distributed Banking System schema.
-- Written to run on CockroachDB v23.1 (and, for local logic tests only, PostgreSQL).
-- Changes vs. the original team version:
--   * STRING -> TEXT (identical in CockroachDB, also portable)
--   * transfers.request_hash added: detects "same idempotency key, different payload"
--   * extra CHECK constraints (currency format, non-empty name, status values)
--   * indexes are separate statements (portable); IF NOT EXISTS makes the file re-runnable

CREATE TABLE IF NOT EXISTS customers (
  id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),   -- random UUID: no sequential hotspot
  name       TEXT NOT NULL CHECK (length(trim(name)) > 0),
  email      TEXT NOT NULL UNIQUE,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS accounts (
  id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  customer_id UUID NOT NULL REFERENCES customers(id),
  balance     DECIMAL(18,2) NOT NULL DEFAULT 0 CHECK (balance >= 0),  -- never negative
  currency    TEXT NOT NULL DEFAULT 'EGP' CHECK (currency ~ '^[A-Z]{3}$'),
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_accounts_customer ON accounts (customer_id);

CREATE TABLE IF NOT EXISTS transfers (
  id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  idempotency_key TEXT NOT NULL UNIQUE,          -- DB-level uniqueness = the idempotency guard
  request_hash    TEXT NOT NULL,                 -- sha256 of (from,to,amount) of the first request
  from_account    UUID NOT NULL REFERENCES accounts(id),
  to_account      UUID NOT NULL REFERENCES accounts(id),
  amount          DECIMAL(18,2) NOT NULL CHECK (amount > 0),
  status          TEXT NOT NULL DEFAULT 'COMPLETED' CHECK (status IN ('COMPLETED')),
  created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
  CHECK (from_account <> to_account)
);
CREATE INDEX IF NOT EXISTS idx_transfers_from ON transfers (from_account, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_transfers_to   ON transfers (to_account, created_at DESC);
