# Distributed Banking Transfer System (CockroachDB v23.1)

Course project - Distributed Database Systems, Alexandria University, Fall 2026.
A small banking API (customers, accounts, money transfers) on a **3-node CockroachDB cluster** behind **HAProxy**, with serialization retry, idempotent transfers and connection failover.

> **Verification status (read this first).** The code was written and tested in an environment with no Docker and no CockroachDB.
> What *was* run: the full pytest suite (48 tests), a concurrent-write run and a database-restart-under-load run, all on **PostgreSQL 16 in SERIALIZABLE mode** as a stand-in (results in `docs/results/POSTGRES_PROXY_*`).
> What was **not** run: `docker compose`, the real 3-node cluster, HAProxy, the real node-kill test, the load test numbers and node-utilisation measurements. These must be run by the team on Docker (steps below) before submission; the report has marked places for the results. See "Verification status" at the end.

## 1. Architecture
![architecture](docs/architecture.png)

Client -> FastAPI (Python, psycopg 3 pool) -> HAProxy :26257 -> roach1/roach2/roach3.

## 2. Database schema & ERD
`db/schema.sql`, ERD in `docs/erd.png` (the team's original ERDPlus drawing is kept as `docs/erdplus_original.png`; it predates the added `request_hash` column).

* UUID primary keys (`gen_random_uuid()`) - random keys spread writes; sequential IDs would hammer one range (hotspot).
* `DECIMAL(18,2)` for money, `CHECK (balance >= 0)`, `CHECK (amount > 0)`, `CHECK (from_account <> to_account)`, foreign keys, `UNIQUE(email)`, `UNIQUE(idempotency_key)`.
* Indexes: `accounts(customer_id)`, `transfers(from_account, created_at DESC)`, `transfers(to_account, created_at DESC)`.
* Changes from the original: `STRING`->`TEXT`, added `transfers.request_hash`, extra CHECKs, indexes as separate re-runnable statements, seed made re-runnable.

### Data distribution (do not assume it is even)
With 3 nodes and replication factor 3 (default), **every range has a replica on every node** - so each node holds all the data. What can be uneven is *leaseholders* (the replica that serves reads/coordinates writes). Tiny tables fit in one range, so one node is leaseholder for all of `accounts`. Check the real picture:
```
docker compose exec roach1 ./cockroach sql --insecure --database=bank -e "SHOW RANGES FROM TABLE accounts"
```
To spread leaseholders for the demo: `ALTER TABLE accounts SPLIT AT SELECT gen_random_uuid() FROM generate_series(1,8); ALTER TABLE accounts SCATTER;` (`scripts/check_distribution.sql` has all queries). Write down what you observe in the report.

## 3. Quick start (Windows PowerShell with Docker Desktop, or Linux/macOS)
```powershell
git clone <your repo>; cd bank-project
docker compose up -d                  # starts 3 nodes, initialises ONCE, loads schema+seed, then HAProxy
docker compose ps                     # roach1-3 should become "healthy"; init = Exited (0)
docker compose logs init              # shows "[init] done: 100 customers in bank"

python -m venv .venv
.\.venv\Scripts\Activate.ps1          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env                # Linux/macOS: cp .env.example .env
$env:DATABASE_URL = "postgresql://root@localhost:26257/bank?sslmode=disable"   # bash: export ...
uvicorn app.main:app --port 8000
```
Consoles: DB Console http://localhost:8080 (8081, 8082 for other nodes) - HAProxy stats http://localhost:8404.
**Security:** the cluster runs `--insecure` (no TLS/passwords). Local development only; never for real data.
Windows note: `.gitattributes` forces LF for `*.sh`; if `init` fails with `bash\r`, run `git add --renormalize .`.

## 4. API
| Method & path | Purpose |
|---|---|
| `POST /customers` `{name,email,id?}` | create customer |
| `POST /accounts` `{customer_id,initial_balance,currency,id?}` | create account |
| `GET /accounts/{id}` | balance |
| `GET /customers/{id}/accounts` | customer's accounts |
| `POST /transfers` + header `Idempotency-Key` `{from_account,to_account,amount}` | transfer (amount is a decimal **string**) |
| `GET /transfers/{idempotency_key}` | transfer status (resolves "did it go through?") |
| `GET /accounts/{id}/transfers?limit=` | history |
Errors: 404 not found, 409 insufficient funds / currency mismatch / idempotency conflict / duplicate email, 422 validation, 503 database unavailable / retries exhausted / outcome unknown.
```powershell
curl.exe -X POST localhost:8000/transfers -H "Idempotency-Key: demo-1" -H "Content-Type: application/json" -d '{\"from_account\":\"<A>\",\"to_account\":\"<B>\",\"amount\":\"100.00\"}'
```

## 5. How transfers work (`app/transfers.py`)
One transaction: (1) lock both account rows `FOR UPDATE` in id order, check existence + same currency; (2) insert the transfer row with `ON CONFLICT (idempotency_key) DO NOTHING`; if the key already exists, return the stored transfer (or 409 if the payload differs); (3) `UPDATE ... SET balance = balance - x WHERE id=.. AND balance >= x` (the check and the debit are one statement - no read-then-write race); (4) credit; commit. Any failure rolls back everything, including the idempotency row.
CockroachDB runs everything at **SERIALIZABLE** isolation: concurrent transactions behave as if executed one at a time, and when that cannot be achieved one is aborted with SQLSTATE `40001`.

## 6. Three different reliability mechanisms (`app/transaction_retry.py`)
1. **Serialization retry** - `40001` -> the whole transaction rolled back -> re-run the whole function with exponential backoff + jitter, max `SERIALIZATION_MAX_RETRIES`. Other errors are not retried.
2. **Connection retry** - cannot connect / connection dies -> wait, take a new connection (HAProxy routes it to a healthy node), run again. If the connection died mid-transaction we *do not know* if it committed.
3. **Idempotent replay** - what makes (2) safe: transfers carry an `Idempotency-Key`; customers/accounts use a client-side UUID chosen before the retry loop. Replaying has the effect of running once.
If we give up after an ambiguous failure the API answers 503 `OutcomeUnknown`; the client re-sends the same key or calls `GET /transfers/{key}`.
**HAProxy never retries SQL**; it only routes new connections to nodes passing `/health?ready=1`.
Why a UNIQUE constraint alone is not idempotency: it only stops the second *insert*; it does not return the original result, does not detect same-key/different-payload, and if the key were stored separately from the balance changes a crash between them would either double-pay or lose the record. Here key + balances commit atomically and `request_hash` detects conflicts.

## 7. Tests
```powershell
# real CockroachDB (database must end in _test; tests DELETE all rows)
$env:TEST_DATABASE_URL = "postgresql://root@localhost:26257/bank_test?sslmode=disable"
pytest -v
```
Covers: constraints, transfers (success, insufficient funds, unknown accounts, bad amounts, same account, currency mismatch), atomicity/rollback, concurrent transfers (money conserved, no overdraft), concurrent duplicate keys, same key/different payload, simulated lost response after commit, injected `40001` retries, injected connection failures, REST layer.
`tests/test_failover.py` *simulates* connection loss; the real node kill is `scripts/node_failure_test.py`.

## 8. Stress tests
**A - node failure** (API running, cluster up):
```powershell
python scripts/node_failure_test.py --duration 60 --kill-at 20 --restart-at 40 --victim roach2
```
It stops/starts the container, keeps clients sending (re-sending the same key on errors) and finally checks in SQL: money conserved, no duplicate keys, every acknowledged transfer present, no negative balances. Output: `docs/results/node_failure_result.json`. Also screenshot HAProxy stats (http://localhost:8404) while `roach2` is down. Expect a short dip/errors around the kill (connections to the dead node break) - record what you actually see. With 3 nodes and RF=3, losing one node keeps quorum (2 of 3); losing two does not - try it and document it.
**B - concurrent insertions:** `python scripts/node_failure_test.py --no-chaos --duration 30` plus `pytest tests/test_concurrency.py`.

## 9. Load test & node utilisation
```powershell
python scripts/node_metrics.py snapshot > before.json
locust -f load_testing/locustfile.py --headless -u 50 -r 10 -t 60s --host http://localhost:8000 --csv docs/results/load_50
python scripts/node_metrics.py snapshot > after.json
python scripts/node_metrics.py diff before.json after.json
```
Repeat with `-u 100` and `-u 200`. Run uvicorn with `--workers 4` for higher loads. Locust CSVs give requests, failures, avg/median/p95, req/s. Compare per-node SQL query counts (DB Console -> Metrics -> SQL, and `node_metrics.py`) and leaseholders/replicas per node. Explain imbalances (e.g. leaseholder concentration on one node, HAProxy round-robin is per *connection*, so pooled long-lived connections spread by connection not by query).
In the Locust test a `409 InsufficientFunds` counts as a correct response (the system refused to overdraw).

## 10. Troubleshooting
* `init` keeps retrying: `docker compose logs init roach1`. Never delete volumes without meaning to (`docker compose down -v` erases all data).
* HAProxy shows nodes DOWN: nodes not initialised yet, or port 8080 health check failing.
* `pytest` refuses to run: `TEST_DATABASE_URL` must point to a database whose name ends in `_test`.
* Port 26257/8080 already in use: stop other Cockroach/Postgres instances.

## 11. Verification status
| Item | Status |
|---|---|
| Python app, 48 pytest tests | **Passed on PostgreSQL 16 (SERIALIZABLE) only.** Not yet run on CockroachDB |
| Concurrent writes (5,165 transfers, 20 clients) | Passed on PostgreSQL proxy |
| DB restart under load (10,403 transfers, 10 needed replay, invariants held) | Passed on PostgreSQL proxy (single node outage, not a 3-node failover) |
| Locust script | Runs (20 s smoke test, 0 failures) on PostgreSQL proxy; **no benchmark numbers reported** |
| docker-compose, init script, HAProxy config | **Written, not executed** (no Docker available) |
| 3-node cluster, node-kill demo, data distribution, node utilisation, DB Console screenshots | **Not verified - team must run** |
| CockroachDB-specific points to confirm | `SELECT ... FOR UPDATE` and `SHOW RANGES` output columns on v23.1; metric names in `node_metrics.py`; `bash` present in the cockroach image (`init` service) |
